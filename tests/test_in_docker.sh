#!/usr/bin/env bash
# ==============================================================================
# Script: test_in_docker.sh
# Purpose: End-to-end validation of BIND9 + lps-domain-api + domain-dns CLI
# Target OS: Debian 13 (Trixie) in Docker
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
IMAGE="debian:trixie"
CONTAINER_NAME="test-domain-dns-$(date +%s)"

echo "=========================================================="
echo " Running Domain BIND9 + REST API E2E Test in Docker (${IMAGE})"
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
docker exec "${CONTAINER_NAME}" bash -c \
    "apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends bash sudo curl vim python3 python3-pip python3-venv bind9 bind9utils dnsutils procps"

echo "[+] Step 2: Running BIND9, zones, security, API server & CLI installers..."
docker exec "${CONTAINER_NAME}" bash scripts/03_install_bind.sh
docker exec "${CONTAINER_NAME}" bash scripts/04_configure_zones.sh
docker exec "${CONTAINER_NAME}" bash scripts/05_configure_security.sh
docker exec -e DOMAIN_API_KEY="docker-e2e-domain-key-1234567890" "${CONTAINER_NAME}" bash scripts/06_install_api_server.sh
docker exec "${CONTAINER_NAME}" bash scripts/07_setup_tools.sh

echo "[+] Step 3: Starting named and lps-domain-api (uvicorn) inside container..."
docker exec "${CONTAINER_NAME}" named -u bind
docker exec -d "${CONTAINER_NAME}" bash -c \
    "set -a; source /etc/lps-domain/.env; set +a; cd /opt/lps-domain-api && /opt/lps-domain-api/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8082"
sleep 2

echo "[+] Step 4: Validating REST API + domain-dns transactional workflow..."
docker exec "${CONTAINER_NAME}" domain-dns --help
docker exec "${CONTAINER_NAME}" domain-dns health
docker exec "${CONTAINER_NAME}" domain-dns list --filter auth-server
docker exec "${CONTAINER_NAME}" domain-dns ipam 146.164.147.0/24
docker exec "${CONTAINER_NAME}" domain-dns add test-node 146.164.147.250 --stage
docker exec "${CONTAINER_NAME}" domain-dns changes
docker exec "${CONTAINER_NAME}" domain-dns commit -m "E2E add test-node"
docker exec "${CONTAINER_NAME}" domain-dns lookup test-node
docker exec "${CONTAINER_NAME}" domain-dns remove test-node -m "E2E remove test-node"
docker exec "${CONTAINER_NAME}" domain-dns audit

echo "[+] Step 5: Testing MOTD banner output..."
docker exec "${CONTAINER_NAME}" /etc/update-motd.d/00-main-message

echo "=========================================================="
echo " [✔] All Domain BIND9 + REST API E2E tests passed!"
echo "=========================================================="
