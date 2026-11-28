#!/usr/bin/env bash
# ==============================================================================
# Script: test_in_docker.sh
# Purpose: Validate domain BIND9 installation, zone files, and domain-dns CLI
# Target OS: Debian 13 (Trixie) in Docker
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
IMAGE="debian:trixie"
CONTAINER_NAME="test-domain-dns-$(date +%s)"

echo "=========================================================="
echo " Running Domain BIND9 DNS Test in Docker (${IMAGE})"
echo "=========================================================="

if ! command -v docker >/dev/null 2>&1; then
    echo "[-] Error: docker is not installed or not in PATH."
    exit 1
fi

echo "[+] Starting Docker container: ${CONTAINER_NAME}..."
docker run -d --name "${CONTAINER_NAME}" -v "${REPO_DIR}:/workspace" -w /workspace "${IMAGE}" sleep 3600

cleanup() {
    echo "[+] Cleaning up Docker container..."
    docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[+] Step 1: Installing base packages..."
docker exec "${CONTAINER_NAME}" bash -c "apt-get update -y && apt-get install -y --no-install-recommends bash sudo curl vim python3 python3-pip python3-typer python3-rich bind9 bind9utils dnsutils procps"

echo "[+] Step 2: Running BIND9 installation scripts (03, 04, 05)..."
docker exec "${CONTAINER_NAME}" bash scripts/03_install_bind.sh
docker exec "${CONTAINER_NAME}" bash scripts/04_configure_zones.sh
docker exec "${CONTAINER_NAME}" bash scripts/05_configure_security.sh

echo "[+] Step 3: Starting named daemon..."
docker exec "${CONTAINER_NAME}" named -u bind

echo "[+] Step 4: Validating domain-dns CLI tool..."
docker exec "${CONTAINER_NAME}" domain-dns --help
docker exec "${CONTAINER_NAME}" domain-dns check
docker exec "${CONTAINER_NAME}" domain-dns list --filter auth-server

echo "[+] Step 5: Testing dynamic record addition..."
docker exec "${CONTAINER_NAME}" domain-dns add test-node 146.164.147.250 --no-reload
docker exec "${CONTAINER_NAME}" domain-dns check
docker exec "${CONTAINER_NAME}" domain-dns list --filter test-node

echo "[+] Step 6: Testing record removal..."
docker exec "${CONTAINER_NAME}" domain-dns remove test-node --no-reload
docker exec "${CONTAINER_NAME}" domain-dns check

echo "=========================================================="
echo " [✔] All Domain DNS tests passed successfully in Docker!"
echo "=========================================================="
