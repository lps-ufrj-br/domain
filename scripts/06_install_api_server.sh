#!/usr/bin/env bash
# ==============================================================================
# Script: 06_install_api_server.sh
# Purpose: Install LPS Domain FastAPI REST Server (/opt/lps-domain-api)
#          and configure systemd service (lps-domain-api.service)
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
ENV_FILE="${BASE_DIR}/config.env"
TOKEN_FILE="${BASE_DIR}/token.key"
SERVER_SRC_DIR="${BASE_DIR}/server"
INSTALL_DIR="/opt/lps-domain-api"
DOMAIN_ENV_DIR="/etc/lps-domain"
DOMAIN_ENV_FILE="${DOMAIN_ENV_DIR}/.env"

if [[ -f "${ENV_FILE}" ]]; then
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
fi

echo "=========================================================="
echo " [06] Installing LPS Domain FastAPI REST Server"
echo " Source : ${SERVER_SRC_DIR}"
echo " Target : ${INSTALL_DIR}"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)." >&2
    exit 1
fi

if [[ ! -d "${SERVER_SRC_DIR}/app" ]]; then
    echo "[-] Error: Server source directory not found: ${SERVER_SRC_DIR}/app" >&2
    exit 1
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "[+] Installing python3-venv..."
    apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-venv python3-pip
fi

if [[ -z "${DOMAIN_API_KEY:-}" && -r "${DOMAIN_ENV_FILE}" ]]; then
    DOMAIN_API_KEY="$(awk -F'=' '/^DOMAIN_API_KEY=/ {sub(/^[^=]*=/, ""); gsub(/^["'\'']|["'\'']$/, ""); print; exit}' "${DOMAIN_ENV_FILE}" 2>/dev/null || true)"
fi
if [[ -z "${DOMAIN_API_KEY:-}" ]]; then
    if [[ -f "${TOKEN_FILE}" ]]; then
        DOMAIN_API_KEY="$(tr -d '\r\n' < "${TOKEN_FILE}")"
    else
        echo "[+] DOMAIN_API_KEY not set; generating a 64-hex-char random API key..."
        DOMAIN_API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
        printf '%s\n' "${DOMAIN_API_KEY}" > "${TOKEN_FILE}"
        chmod 0600 "${TOKEN_FILE}"
    fi
fi

DOMAIN_API_BIND="${DOMAIN_API_BIND:-0.0.0.0}"
DOMAIN_API_PORT="${DOMAIN_API_PORT:-8082}"
DOMAIN_API_URL="${DOMAIN_API_URL:-http://127.0.0.1:${DOMAIN_API_PORT}}"
DOMAIN_API_ENABLE_DOCS="${DOMAIN_API_ENABLE_DOCS:-true}"
DOMAIN_STATE_DIR="${DOMAIN_STATE_DIR:-/var/lib/lps-domain}"
DOMAIN_REVISIONS_DIR="${DOMAIN_REVISIONS_DIR:-/var/backups/lps-domain/revisions}"

mkdir -p "${DOMAIN_ENV_DIR}" "${DOMAIN_STATE_DIR}" "${DOMAIN_REVISIONS_DIR}"
chmod 0700 "${DOMAIN_STATE_DIR}" "${DOMAIN_REVISIONS_DIR}"

cat <<EOF > "${DOMAIN_ENV_FILE}"
DOMAIN_NAME=${DOMAIN_NAME:-lps.ufrj.br}
ZONE_DIR=${ZONE_DIR:-/etc/bind/zones}
NAMED_CONF=${NAMED_CONF:-/etc/bind/named.conf}
DOMAIN_API_BIND=${DOMAIN_API_BIND}
DOMAIN_API_PORT=${DOMAIN_API_PORT}
DOMAIN_API_URL=${DOMAIN_API_URL}
DOMAIN_API_KEY=${DOMAIN_API_KEY}
DOMAIN_API_ENABLE_DOCS=${DOMAIN_API_ENABLE_DOCS}
DOMAIN_STATE_DIR=${DOMAIN_STATE_DIR}
DOMAIN_REVISIONS_DIR=${DOMAIN_REVISIONS_DIR}
EOF
chmod 0600 "${DOMAIN_ENV_FILE}"

mkdir -p "${INSTALL_DIR}"
rm -rf "${INSTALL_DIR}/app"
cp -a "${SERVER_SRC_DIR}/app" "${INSTALL_DIR}/app"
cp -f "${SERVER_SRC_DIR}/requirements.txt" "${INSTALL_DIR}/requirements.txt"

if [[ ! -d "${INSTALL_DIR}/.venv" ]]; then
    echo "[+] Creating Python virtual environment at ${INSTALL_DIR}/.venv..."
    python3 -m venv "${INSTALL_DIR}/.venv"
fi

echo "[+] Installing pinned FastAPI/Uvicorn/Pydantic dependencies..."
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip >/dev/null
"${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir --only-binary=:all: -r "${INSTALL_DIR}/requirements.txt" \
    || "${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir -r "${INSTALL_DIR}/requirements.txt"

if [[ -f "${SERVER_SRC_DIR}/lps-domain-api.service" ]]; then
    install -o root -g root -m 0644 "${SERVER_SRC_DIR}/lps-domain-api.service" /etc/systemd/system/lps-domain-api.service
fi

if [[ ! -f /.dockerenv ]] && command -v systemctl >/dev/null 2>&1; then
    echo "[+] Enabling and starting lps-domain-api.service..."
    systemctl daemon-reload
    systemctl enable lps-domain-api.service
    systemctl restart lps-domain-api.service
    sleep 1
    if curl -fsS "http://127.0.0.1:${DOMAIN_API_PORT}/health" >/dev/null 2>&1; then
        echo "[✔] lps-domain-api is healthy on http://${DOMAIN_API_BIND}:${DOMAIN_API_PORT}"
    else
        echo "[!] Warning: lps-domain-api started but /health did not respond yet. Check: journalctl -u lps-domain-api -n 30"
    fi
else
    echo "[i] Container environment detected — skipped systemctl start (start uvicorn manually for tests)."
fi

echo "[✔] Domain REST API server installed at ${INSTALL_DIR}."
