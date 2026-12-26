#!/usr/bin/env bash
# ==============================================================================
# Script: 07_setup_tools.sh
# Purpose: Install portable lps-domain-api SDK + domain-dns CLI wrapper
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
API_SRC_DIR="${BASE_DIR}/api"
INSTALL_DIR="/opt/lps-domain-api"
VENV_DIR="${INSTALL_DIR}/.venv"
TOOLS_DST_DIR="/usr/local/sbin"

echo "=========================================================="
echo " [07] Installing Domain SDK & CLI Tool (domain-dns)"
echo " Source : ${API_SRC_DIR}"
echo " Target : ${TOOLS_DST_DIR}/domain-dns"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)." >&2
    exit 1
fi

if [[ ! -f "${API_SRC_DIR}/pyproject.toml" ]]; then
    echo "[-] Error: Client SDK directory not found: ${API_SRC_DIR}" >&2
    exit 1
fi

if [[ ! -d "${VENV_DIR}" ]]; then
    echo "[+] Creating Python virtual environment at ${VENV_DIR}..."
    mkdir -p "${INSTALL_DIR}"
    python3 -m venv "${VENV_DIR}"
fi

echo "[+] Installing lps-domain-api package into ${VENV_DIR}..."
"${VENV_DIR}/bin/pip" install --no-cache-dir --upgrade "${API_SRC_DIR}"

mkdir -p "${TOOLS_DST_DIR}"
cat <<EOF > "${TOOLS_DST_DIR}/domain-dns"
#!/usr/bin/env bash
exec "${VENV_DIR}/bin/domain-dns" "\$@"
EOF
chmod 0755 "${TOOLS_DST_DIR}/domain-dns"
chown root:root "${TOOLS_DST_DIR}/domain-dns"
echo "[+] Installed: ${TOOLS_DST_DIR}/domain-dns -> ${VENV_DIR}/bin/domain-dns"

echo "[✔] Domain CLI tool deployed to ${TOOLS_DST_DIR}."
