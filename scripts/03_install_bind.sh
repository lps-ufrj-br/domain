#!/usr/bin/env bash
# ==============================================================================
# Script: 03_install_bind.sh
# Purpose: Install and configure BIND9 name server and service directories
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

echo "=========================================================="
echo " [03] Installing and Configuring BIND9 DNS Service"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

echo "[+] Installing BIND9 and administration utilities..."
apt-get install -y --no-install-recommends \
    bind9 \
    bind9utils \
    bind9-doc \
    bind9-host

echo "[+] Creating zone directories: ${ZONE_DIR}..."
mkdir -p "${ZONE_DIR}"
mkdir -p /var/cache/bind
chown -R bind:bind /var/cache/bind "${ZONE_DIR}"

# Copy BIND9 base configurations from files/bind/
echo "[+] Deploying named.conf options and configurations..."
cp -f "${BASE_DIR}/files/bind/named.conf.options" /etc/bind/named.conf.options
cp -f "${BASE_DIR}/files/bind/named.conf.local" /etc/bind/named.conf.local

if [[ -f "${BASE_DIR}/files/bind9" ]]; then
    cp -f "${BASE_DIR}/files/bind9" /etc/default/bind9
fi

echo "[✔] BIND9 service files configured successfully."
