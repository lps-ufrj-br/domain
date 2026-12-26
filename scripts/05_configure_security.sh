#!/usr/bin/env bash
# ==============================================================================
# Script: 05_configure_security.sh
# Purpose: Configure UFW firewall (DNS port 53 + LAN-scoped REST API 8082) and MOTD
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
ENV_FILE="${BASE_DIR}/config.env"

if [[ -f "${ENV_FILE}" ]]; then
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
fi

DOMAIN_API_PORT="${DOMAIN_API_PORT:-8082}"
DOMAIN_API_ALLOWED_SUBNET="${DOMAIN_API_ALLOWED_SUBNET:-146.164.147.0/24}"

echo "=========================================================="
echo " [05] Configuring Security, Firewall (UFW), and MOTD"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

# 1. Install MOTD welcome banner
echo "[+] Configuring welcome message banner in /etc/update-motd.d/00-main-message..."
if [[ -f "${BASE_DIR}/files/00-main-message" ]]; then
    mkdir -p /etc/update-motd.d
    cp -f "${BASE_DIR}/files/00-main-message" /etc/update-motd.d/00-main-message
    chmod +x /etc/update-motd.d/00-main-message
fi

# 2. Configure UFW Firewall rules
echo "[+] Configuring UFW firewall rules for DNS (53) and REST API (${DOMAIN_API_PORT})..."
if command -v ufw >/dev/null 2>&1; then
    ufw allow OpenSSH || ufw allow 22/tcp
    ufw allow 53/tcp comment "BIND9 DNS TCP"
    ufw allow 53/udp comment "BIND9 DNS UDP"
    ufw allow from "${DOMAIN_API_ALLOWED_SUBNET}" to any port "${DOMAIN_API_PORT}" proto tcp \
        comment "LPS Domain REST API (internal LAN)"
    echo "[+] UFW rules configured (API port ${DOMAIN_API_PORT}/tcp allowed from ${DOMAIN_API_ALLOWED_SUBNET})."
fi

# 3. Ensure BIND9 is enabled and running (without disrupting live zones unnecessarily)
if [[ ! -f /.dockerenv ]] && command -v systemctl >/dev/null 2>&1; then
    systemctl enable bind9 2>/dev/null || systemctl enable named 2>/dev/null || true
    if ! systemctl is-active --quiet bind9 2>/dev/null && ! systemctl is-active --quiet named 2>/dev/null; then
        systemctl start bind9 2>/dev/null || systemctl start named 2>/dev/null || true
    fi
fi

echo "[✔] Domain DNS security setup complete."
