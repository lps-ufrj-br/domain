#!/usr/bin/env bash
# ==============================================================================
# Script: 05_configure_security.sh
# Purpose: Install CLI management tools, configure UFW firewall and start BIND9
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"

echo "=========================================================="
echo " [05] Configuring Security, Firewall, and Management CLI"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

# 1. Install domain-dns tool to /usr/local/sbin
echo "[+] Installing /usr/local/sbin/domain-dns..."
cp -f "${BASE_DIR}/files/tools/domain-dns" /usr/local/sbin/domain-dns
chmod 755 /usr/local/sbin/domain-dns

# 2. Install MOTD welcome banner
echo "[+] Configuring welcome message banner in /etc/update-motd.d/00-main-message..."
if [[ -f "${BASE_DIR}/files/00-main-message" ]]; then
    mkdir -p /etc/update-motd.d
    cp -f "${BASE_DIR}/files/00-main-message" /etc/update-motd.d/00-main-message
    chmod +x /etc/update-motd.d/00-main-message
fi

# 3. Configure UFW Firewall rules
echo "[+] Configuring UFW firewall rules for DNS (port 53 TCP/UDP)..."
if command -v ufw >/dev/null 2>&1; then
    ufw allow "Bind9" || {
        ufw allow 53/tcp comment "BIND9 DNS TCP"
        ufw allow 53/udp comment "BIND9 DNS UDP"
    }
    ufw allow OpenSSH || ufw allow 22/tcp
    echo "[+] UFW DNS rules configured."
fi

# 4. Enable and restart BIND9 service
echo "[+] Starting and enabling BIND9 service..."
if command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload || true
    systemctl enable bind9 || systemctl enable named || true
    systemctl restart bind9 || systemctl restart named || true
    systemctl status bind9 --no-pager || true
fi

echo "[✔] Domain DNS service setup complete."
