#!/usr/bin/env bash
# ==============================================================================
# Script: 02_install_base.sh
# Purpose: Update repositories and install base system utilities and Python deps
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

echo "=========================================================="
echo " [02] Installing Base System Dependencies and Utilities"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)."
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

echo "[+] Updating apt repositories..."
apt-get update -y

echo "[+] Installing essential management and networking tools..."
apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    wget \
    vim \
    net-tools \
    iproute2 \
    dnsutils \
    ufw \
    sudo \
    locales \
    python3 \
    python3-pip \
    python3-venv \
    python3-typer \
    python3-rich

# Configure and generate UTF-8 locales to prevent SSH setlocale warnings
echo "[+] Configuring system locales (en_US.UTF-8, pt_BR.UTF-8)..."
sed -i 's/^# *\(en_US.UTF-8 UTF-8\)/\1/' /etc/locale.gen 2>/dev/null || true
sed -i 's/^# *\(pt_BR.UTF-8 UTF-8\)/\1/' /etc/locale.gen 2>/dev/null || true
locale-gen 2>/dev/null || true
update-locale LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 2>/dev/null || true

# Prevent macOS/remote SSH clients from pushing invalid LC_CTYPE=UTF-8 into Linux sessions
if [ -f /etc/ssh/sshd_config ]; then
    sed -i 's/^[[:space:]]*AcceptEnv/#AcceptEnv/' /etc/ssh/sshd_config
    if [ ! -f /.dockerenv ]; then
        systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
    fi
fi

echo "[✔] Base system utilities installed successfully."
