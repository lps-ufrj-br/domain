# ==============================================================================
# Makefile for LPS Domain DNS Server (BIND9)
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV_FILE := config.env
include $(ENV_FILE)
export

.PHONY: help install configure-env test check reload status clean

help:
	@echo "======================================================================"
	@echo " LPS Domain DNS Server (BIND9) - Installation & Management"
	@echo "======================================================================"
	@echo "Available targets:"
	@echo "  make install        - Interactively configure and run full setup (01-05)"
	@echo "  make configure-env  - Prompt and generate $(ENV_FILE)"
	@echo "  make test           - Run full validation test in Debian 13 Docker"
	@echo "  make check          - Run domain-dns check (named-checkconf / zones)"
	@echo "  make reload         - Reload BIND9 zones via domain-dns reload"
	@echo "  make status         - Show BIND9 systemd service status"
	@echo "  make clean          - Clean temporary files and caches"
	@echo "======================================================================"

configure-env:
	@echo "--- Configuring $(ENV_FILE) ---"
	@read -p "Enter DNS Server IP [$(DNS_SERVER_IP)]: " dns_ip; \
	dns_ip=$${dns_ip:-$(DNS_SERVER_IP)}; \
	read -p "Enter DNS Hostname [$(DNS_HOSTNAME)]: " dns_host; \
	dns_host=$${dns_host:-$(DNS_HOSTNAME)}; \
	read -p "Enter Domain Name [$(DOMAIN_NAME)]: " dom_name; \
	dom_name=$${dom_name:-$(DOMAIN_NAME)}; \
	read -p "Enter Gateway IP [$(DNS_GATEWAY)]: " gw_ip; \
	gw_ip=$${gw_ip:-$(DNS_GATEWAY)}; \
	echo "# Auto-generated config.env" > $(ENV_FILE); \
	echo "DNS_SERVER_IP=\"$$dns_ip\"" >> $(ENV_FILE); \
	echo "DNS_NETMASK=\"$(DNS_NETMASK)\"" >> $(ENV_FILE); \
	echo "DNS_GATEWAY=\"$$gw_ip\"" >> $(ENV_FILE); \
	echo "DNS_HOSTNAME=\"$$dns_host\"" >> $(ENV_FILE); \
	echo "DOMAIN_NAME=\"$$dom_name\"" >> $(ENV_FILE); \
	echo "DNS_FORWARDERS=\"$(DNS_FORWARDERS)\"" >> $(ENV_FILE); \
	echo "TRUSTED_NETWORKS=\"$(TRUSTED_NETWORKS)\"" >> $(ENV_FILE); \
	echo "DNS_ADMIN_EMAIL=\"$(DNS_ADMIN_EMAIL)\"" >> $(ENV_FILE); \
	echo "ZONE_DIR=\"$(ZONE_DIR)\"" >> $(ENV_FILE); \
	echo "[✔] Saved configuration to $(ENV_FILE)"

install:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo "[-] Error: 'make install' must be run as root (or with sudo)."; \
		exit 1; \
	fi
	@echo "Starting full installation for LPS Domain DNS Server..."
	@bash scripts/01_setup_network.sh
	@bash scripts/02_install_base.sh
	@bash scripts/03_install_bind.sh
	@bash scripts/04_configure_zones.sh
	@bash scripts/05_configure_security.sh
	@echo "======================================================================"
	@echo "[✔] LPS Domain DNS Server installed successfully!"
	@echo "Use '/usr/local/sbin/domain-dns --help' to manage records."
	@echo "======================================================================"

test:
	@bash tests/test_in_docker.sh

check:
	@if command -v domain-dns >/dev/null 2>&1; then \
		domain-dns check; \
	else \
		python3 files/tools/domain-dns check; \
	fi

reload:
	@if command -v domain-dns >/dev/null 2>&1; then \
		domain-dns reload; \
	else \
		python3 files/tools/domain-dns reload; \
	fi

status:
	@systemctl status bind9 --no-pager || systemctl status named --no-pager

clean:
	@rm -rf /tmp/test-domain*
