#!/usr/bin/env bash
# ==============================================================================
# Script: 04_configure_zones.sh
# Purpose: Deploy forward and reverse zones and validate syntax with named-checkzone
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
ENV_FILE="${BASE_DIR}/config.env"

if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$ENV_FILE"
fi

ZONE_DIR="${ZONE_DIR:-/etc/bind/zones}"
DOMAIN_NAME="${DOMAIN_NAME:-lps.ufrj.br}"

echo "=========================================================="
echo " [04] Deploying DNS Zones and Validating Configuration"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

mkdir -p "${ZONE_DIR}"

echo "[+] Copying forward and reverse zones into ${ZONE_DIR}..."
cp -rf "${BASE_DIR}/files/bind/zones/"* "${ZONE_DIR}/"
chown -R bind:bind "${ZONE_DIR}"
chmod 644 "${ZONE_DIR}"/*

echo "[+] Validating global BIND configuration..."
named-checkconf /etc/bind/named.conf

echo "[+] Validating forward zone (${DOMAIN_NAME})..."
named-checkzone "${DOMAIN_NAME}" "${ZONE_DIR}/db.lps.ufrj.br"

if [[ -f "${ZONE_DIR}/db.147.164.146" ]]; then
    echo "[+] Validating reverse zone 147.164.146.in-addr.arpa..."
    named-checkzone "147.164.146.in-addr.arpa" "${ZONE_DIR}/db.147.164.146"
fi

if [[ -f "${ZONE_DIR}/db.1.1.10" ]]; then
    echo "[+] Validating reverse zone 1.1.10.in-addr.arpa..."
    named-checkzone "1.1.10.in-addr.arpa" "${ZONE_DIR}/db.1.1.10"
fi

echo "[✔] All BIND9 zones verified without syntax errors."
