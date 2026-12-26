#!/usr/bin/env bash
# ==============================================================================
# Script: 06_setup_tools.sh
# Purpose: Deploy / update all CLI tools from files/tools/ to /usr/local/sbin
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_DIR="$(dirname "$SCRIPT_DIR")"
TOOLS_SRC_DIR="${BASE_DIR}/files/tools"
TOOLS_DST_DIR="/usr/local/sbin"

echo "=========================================================="
echo " [06] Installing / Updating Domain DNS CLI Tools"
echo " Source: ${TOOLS_SRC_DIR} -> ${TOOLS_DST_DIR}"
echo "=========================================================="

if [[ $EUID -ne 0 ]]; then
    echo "[-] Error: This script must be run as root (or with sudo)." >&2
    exit 1
fi

if [[ ! -d "${TOOLS_SRC_DIR}" ]]; then
    echo "[-] Error: Tools directory not found: ${TOOLS_SRC_DIR}" >&2
    exit 1
fi

mkdir -p "${TOOLS_DST_DIR}"

INSTALLED_COUNT=0
for tool_path in "${TOOLS_SRC_DIR}"/*; do
    [[ -f "${tool_path}" ]] || continue
    tool_name="$(basename "${tool_path}")"
    case "${tool_name}" in
        .*|README*|*.md)
            continue
            ;;
    esac

    install -o root -g root -m 0755 "${tool_path}" "${TOOLS_DST_DIR}/${tool_name}"
    echo "[+] Installed: ${TOOLS_DST_DIR}/${tool_name} (root:root 0755)"
    INSTALLED_COUNT=$((INSTALLED_COUNT + 1))
done

echo "[✔] Deployed ${INSTALLED_COUNT} tool(s) to ${TOOLS_DST_DIR}."
