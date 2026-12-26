#!/usr/bin/env bash
# ==============================================================================
# Script: 00_configure_env.sh
# Purpose: Interactive Environment & API Key Assistant for LPS Domain Server
#          Updates config.env and writes ./token.key (chmod 0600) at repo root.
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
CONFIG_FILE="${REPO_DIR}/config.env"
TOKEN_FILE="${REPO_DIR}/token.key"
NONINTERACTIVE="${NONINTERACTIVE:-false}"

if [[ -f "${CONFIG_FILE}" ]]; then
    # shellcheck disable=SC1090
    source "${CONFIG_FILE}"
fi

# Preserve live API key from /etc/lps-domain/.env or ./token.key if config.env was reset by git pull
if [[ -z "${DOMAIN_API_KEY:-}" && -r "/etc/lps-domain/.env" ]]; then
    DOMAIN_API_KEY="$(awk -F'=' '/^DOMAIN_API_KEY=/ {sub(/^[^=]*=/, ""); gsub(/^["'\'']|["'\'']$/, ""); print; exit}' /etc/lps-domain/.env 2>/dev/null || true)"
fi
if [[ -z "${DOMAIN_API_KEY:-}" && -r "${TOKEN_FILE}" ]]; then
    DOMAIN_API_KEY="$(tr -d '\r\n' < "${TOKEN_FILE}")"
fi

CUR_IP="${DNS_SERVER_IP:-146.164.147.2}"
CUR_NETMASK="${DNS_NETMASK:-255.255.255.0}"
CUR_GATEWAY="${DNS_GATEWAY:-146.164.147.1}"
CUR_HOSTNAME="${DNS_HOSTNAME:-ns}"
CUR_DOMAIN="${DOMAIN_NAME:-lps.ufrj.br}"
CUR_FORWARDERS="${DNS_FORWARDERS:-1.1.1.1; 8.8.8.8; 8.8.4.4;}"
CUR_TRUSTED="${TRUSTED_NETWORKS:-127.0.0.0/8; 146.164.147.0/24; 10.1.1.0/24;}"
CUR_ADMIN_EMAIL="${DNS_ADMIN_EMAIL:-netadmin.lps.ufrj.br.}"
CUR_ZONE_DIR="${ZONE_DIR:-/etc/bind/zones}"
CUR_API_BIND="${DOMAIN_API_BIND:-0.0.0.0}"
CUR_API_PORT="${DOMAIN_API_PORT:-8082}"
CUR_API_KEY="${DOMAIN_API_KEY:-}"
CUR_API_DOCS="${DOMAIN_API_ENABLE_DOCS:-true}"
CUR_ALLOWED_SUBNET="${DOMAIN_API_ALLOWED_SUBNET:-146.164.147.0/24}"
CUR_STATE_DIR="${DOMAIN_STATE_DIR:-/var/lib/lps-domain}"
CUR_REV_DIR="${DOMAIN_REVISIONS_DIR:-/var/backups/lps-domain/revisions}"
CUR_ADMIN_USER="${ADMIN_USER:-cluster}"

generate_api_key() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
    else
        python3 -c "import secrets; print(secrets.token_hex(32))"
    fi
}

mask_secret() {
    local val="$1"
    local len="${#val}"
    if [[ "$len" -le 10 ]]; then
        echo "******"
    else
        echo "${val:0:6}...${val: -4}"
    fi
}

escape_dq() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//\$/\\\$}"
    s="${s//\`/\\\`}"
    printf '%s' "$s"
}

echo "=============================================================================="
echo "⚙️  LPS / UFRJ - Domain Server (BIND9 + REST API) Configuration"
echo "=============================================================================="

if [[ "${NONINTERACTIVE}" == "true" ]]; then
    IN_HOSTNAME="${CUR_HOSTNAME}"
    IN_IP="${CUR_IP}"
    IN_NETMASK="${CUR_NETMASK}"
    IN_GATEWAY="${CUR_GATEWAY}"
    IN_DOMAIN="${CUR_DOMAIN}"
    IN_API_BIND="${CUR_API_BIND}"
    IN_API_PORT="${CUR_API_PORT}"
    IN_ALLOWED_SUBNET="${CUR_ALLOWED_SUBNET}"
    IN_API_KEY="${CUR_API_KEY:-$(generate_api_key)}"
else
    echo ""
    echo "🌐 1. DNS Server Identity:"
    read -r -p "   [?] Hostname [${CUR_HOSTNAME}]: " IN_HOSTNAME
    IN_HOSTNAME="${IN_HOSTNAME:-${CUR_HOSTNAME}}"
    read -r -p "   [?] Static IP Address [${CUR_IP}]: " IN_IP
    IN_IP="${IN_IP:-${CUR_IP}}"
    read -r -p "   [?] Subnet Netmask [${CUR_NETMASK}]: " IN_NETMASK
    IN_NETMASK="${IN_NETMASK:-${CUR_NETMASK}}"
    read -r -p "   [?] Default Gateway [${CUR_GATEWAY}]: " IN_GATEWAY
    IN_GATEWAY="${IN_GATEWAY:-${CUR_GATEWAY}}"
    read -r -p "   [?] Primary Domain Name [${CUR_DOMAIN}]: " IN_DOMAIN
    IN_DOMAIN="${IN_DOMAIN:-${CUR_DOMAIN}}"

    echo ""
    echo "🔌 2. Domain REST API (lps-domain-api.service):"
    read -r -p "   [?] API Bind Address (127.0.0.1=local only, 0.0.0.0=LAN) [${CUR_API_BIND}]: " IN_API_BIND
    IN_API_BIND="${IN_API_BIND:-${CUR_API_BIND}}"
    read -r -p "   [?] API Port [${CUR_API_PORT}]: " IN_API_PORT
    IN_API_PORT="${IN_API_PORT:-${CUR_API_PORT}}"
    read -r -p "   [?] UFW Allowed Subnet for API [${CUR_ALLOWED_SUBNET}]: " IN_ALLOWED_SUBNET
    IN_ALLOWED_SUBNET="${IN_ALLOWED_SUBNET:-${CUR_ALLOWED_SUBNET}}"

    echo ""
    echo "🔑 3. REST API Authentication Key (DOMAIN_API_KEY):"
    if [[ -n "${CUR_API_KEY}" ]]; then
        echo "   ℹ️  Existing DOMAIN_API_KEY detected ($(mask_secret "${CUR_API_KEY}"))."
        read -r -p "   [?] Keep existing API key? [Y/n]: " keep_key
        if [[ "${keep_key:-Y}" =~ ^[nN]([oO])?$ ]]; then
            CUR_API_KEY=""
        else
            IN_API_KEY="${CUR_API_KEY}"
        fi
    fi

    if [[ -z "${CUR_API_KEY}" ]]; then
        echo "   ⚠️  DOMAIN_API_KEY not configured in config.env."
        echo "       1) Auto-generate a secure random key (64 hex chars) [Recommended]"
        echo "       2) Enter / paste an existing key manually"
        read -r -p "   [?] Select option [1]: " key_opt
        key_opt="${key_opt:-1}"
        if [[ "${key_opt}" == "2" ]]; then
            while true; do
                read -r -p "   [?] Paste DOMAIN_API_KEY: " IN_API_KEY
                IN_API_KEY="$(echo "${IN_API_KEY}" | xargs)"
                if [[ -n "${IN_API_KEY}" ]]; then
                    break
                fi
                echo "   ❌ API key cannot be empty."
            done
        else
            IN_API_KEY="$(generate_api_key)"
            echo "   ✅ Generated new DOMAIN_API_KEY: $(mask_secret "${IN_API_KEY}")"
        fi
    fi
fi

ESC_API_KEY="$(escape_dq "${IN_API_KEY}")"

cat <<EOF > "${CONFIG_FILE}"
# ==============================================================================
# Domain DNS Server Configuration (BIND9 + REST API)
# LPS / Caloba Cluster Infrastructure - Debian 13 (Trixie)
# ==============================================================================

# Server Network Configuration
DNS_SERVER_IP="\${DNS_SERVER_IP:-${IN_IP}}"
DNS_NETMASK="\${DNS_NETMASK:-${IN_NETMASK}}"
DNS_GATEWAY="\${DNS_GATEWAY:-${IN_GATEWAY}}"
DNS_HOSTNAME="\${DNS_HOSTNAME:-${IN_HOSTNAME}}"
DOMAIN_NAME="\${DOMAIN_NAME:-${IN_DOMAIN}}"

# Upstream DNS Forwarders (separated by semicolons)
DNS_FORWARDERS="\${DNS_FORWARDERS:-${CUR_FORWARDERS}}"

# Trusted subnets allowed to perform recursive DNS queries
TRUSTED_NETWORKS="\${TRUSTED_NETWORKS:-${CUR_TRUSTED}}"

# DNS Admin contact email (in BIND format)
DNS_ADMIN_EMAIL="\${DNS_ADMIN_EMAIL:-${CUR_ADMIN_EMAIL}}"

# Path to BIND9 zones
ZONE_DIR="\${ZONE_DIR:-${CUR_ZONE_DIR}}"

# Domain REST API (FastAPI + Uvicorn systemd service — headless)
DOMAIN_API_BIND="\${DOMAIN_API_BIND:-${IN_API_BIND}}"
DOMAIN_API_PORT="\${DOMAIN_API_PORT:-${IN_API_PORT}}"
DOMAIN_API_URL="\${DOMAIN_API_URL:-http://127.0.0.1:\${DOMAIN_API_PORT}}"
DOMAIN_API_KEY="\${DOMAIN_API_KEY:-${ESC_API_KEY}}"
DOMAIN_API_ENABLE_DOCS="\${DOMAIN_API_ENABLE_DOCS:-${CUR_API_DOCS}}"
DOMAIN_API_ALLOWED_SUBNET="\${DOMAIN_API_ALLOWED_SUBNET:-${IN_ALLOWED_SUBNET}}"
DOMAIN_STATE_DIR="\${DOMAIN_STATE_DIR:-${CUR_STATE_DIR}}"
DOMAIN_REVISIONS_DIR="\${DOMAIN_REVISIONS_DIR:-${CUR_REV_DIR}}"

# Local administrative user (passwordless sudo)
ADMIN_USER="\${ADMIN_USER:-${CUR_ADMIN_USER}}"
EOF
chmod 0600 "${CONFIG_FILE}"

printf '%s\n' "${IN_API_KEY}" > "${TOKEN_FILE}"
chmod 0600 "${TOKEN_FILE}"

echo ""
echo "------------------------------------------------------------------------------"
echo "📋 Configuration Summary (saved to config.env & token.key — chmod 0600):"
echo "   Hostname / IP  : ${IN_HOSTNAME}.${IN_DOMAIN} (${IN_IP} / ${IN_NETMASK}, GW ${IN_GATEWAY})"
echo "   Zones Dir      : ${CUR_ZONE_DIR}"
echo "   REST API       : http://${IN_API_BIND}:${IN_API_PORT} (UFW allow: ${IN_ALLOWED_SUBNET})"
echo "   API Key File   : ${TOKEN_FILE} ($(mask_secret "${IN_API_KEY}"))"
echo "------------------------------------------------------------------------------"
