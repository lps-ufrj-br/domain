#!/usr/bin/env bash
# ==============================================================================
# Script: 01_setup_network.sh
# Purpose: Configure static IP network interface and kernel panic parameters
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

DNS_SERVER_IP="${DNS_SERVER_IP:-146.164.147.2}"
DNS_NETMASK="${DNS_NETMASK:-255.255.255.0}"
DNS_GATEWAY="${DNS_GATEWAY:-146.164.147.1}"
DNS_HOSTNAME="${DNS_HOSTNAME:-ns}"
DOMAIN_NAME="${DOMAIN_NAME:-lps.ufrj.br}"
ADMIN_USER="${ADMIN_USER:-cluster}"

echo "=========================================================="
echo " [01] Configuring Network and Kernel Parameters for DNS Node"
echo " Hostname : ${DNS_HOSTNAME}.${DOMAIN_NAME}"
echo " Static IP: ${DNS_SERVER_IP} / Netmask: ${DNS_NETMASK}"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

# Detect primary ethernet interface (ignoring loopback, virtual, wifi)
INTERFACE=$(ip link | awk -F: '$0 !~ "lo|vir|wl|^[^0-9]"{print $2;getline}' | head -n 1 | tr -d ' ')
if [[ -z "$INTERFACE" ]]; then
    echo "[!] Warning: Could not automatically detect primary network interface. Defaulting to eth0."
    INTERFACE="eth0"
fi

echo "[+] Target network interface: ${INTERFACE}"

# Set hostname
hostnamectl set-hostname "${DNS_HOSTNAME}" || hostname "${DNS_HOSTNAME}"
if ! grep -q "${DNS_SERVER_IP}.*${DNS_HOSTNAME}" /etc/hosts; then
    echo "${DNS_SERVER_IP} ${DNS_HOSTNAME}.${DOMAIN_NAME} ${DNS_HOSTNAME}" >> /etc/hosts
fi

# Configure /etc/network/interfaces
echo "[+] Writing static network configuration to /etc/network/interfaces..."
mkdir -p /etc/network/interfaces.d
rm -f /etc/network/interfaces.d/*
cat <<EOF > /etc/network/interfaces
# Network interfaces configuration
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

auto ${INTERFACE}
iface ${INTERFACE} inet static
    address ${DNS_SERVER_IP}
    netmask ${DNS_NETMASK}
    gateway ${DNS_GATEWAY}
    dns-nameservers 127.0.0.1 1.1.1.1 8.8.8.8
    dns-search ${DOMAIN_NAME}
EOF

# Write persistent /etc/resolv.conf (break any tmpfs symlink & stop DHCP/resolved overwrites)
echo "[+] Writing persistent /etc/resolv.conf..."
if [[ ! -f /.dockerenv ]]; then
    systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
    systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
    dhclient -r "${INTERFACE}" 2>/dev/null || true
    killall dhclient dhcpcd 2>/dev/null || true
    if [[ -f /etc/dhcpcd.conf ]] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then
        echo "nohook resolv.conf" >> /etc/dhcpcd.conf
    fi
fi
chattr -i /etc/resolv.conf 2>/dev/null || true
if [[ -L /etc/resolv.conf ]]; then
    rm -f /etc/resolv.conf
fi
cat <<EOF > /etc/resolv.conf
search ${DOMAIN_NAME}
nameserver 127.0.0.1
nameserver 1.1.1.1
nameserver 8.8.8.8
EOF
chmod 0644 /etc/resolv.conf
if [[ ! -f /.dockerenv ]]; then
    chattr +i /etc/resolv.conf 2>/dev/null || true
fi

# Kernel parameters for server stability
echo "[+] Tuning kernel panic parameters in /etc/sysctl.d/99-dns-server.conf..."
cat <<EOF > /etc/sysctl.d/99-dns-server.conf
vm.panic_on_oom=1
kernel.panic=10
net.core.somaxconn=1024
EOF

sysctl --system >/dev/null 2>&1 || true

# Passwordless sudo for admin user (allows 'sudo su' without password)
if id "${ADMIN_USER}" &>/dev/null; then
    echo "[+] Configuring passwordless sudo for user '${ADMIN_USER}'..."
    usermod -aG sudo "${ADMIN_USER}" 2>/dev/null || true
    mkdir -p /etc/sudoers.d
    echo "${ADMIN_USER} ALL=(ALL:ALL) NOPASSWD: ALL" > "/etc/sudoers.d/${ADMIN_USER}"
    chmod 0440 "/etc/sudoers.d/${ADMIN_USER}"
fi

echo "[✔] Network, kernel settings, and passwordless sudo applied successfully."
