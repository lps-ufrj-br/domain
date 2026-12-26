# ==============================================================================
# Makefile for LPS Domain DNS Server (BIND9)
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV_FILE := config.env
include $(ENV_FILE)
export

.PHONY: help install configure-env setup-tools resolv test check reload status clean

help:
	@echo "======================================================================"
	@echo " LPS Domain DNS Server (BIND9) - Installation & Management"
	@echo "======================================================================"
	@echo "Available targets:"
	@echo "  make install        - Interactively configure and run full setup (01-06)"
	@echo "  make configure-env  - Prompt and generate $(ENV_FILE)"
	@echo "  make setup-tools    - Deploy/update all CLI tools from files/tools/"
	@echo "  make resolv         - Write persistent static /etc/resolv.conf"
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
	@bash scripts/06_setup_tools.sh
	@echo "======================================================================"
	@echo "[✔] LPS Domain DNS Server installed successfully!"
	@echo "Use '/usr/local/sbin/domain-dns --help' to manage records."
	@echo "======================================================================"

setup-tools:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo "[-] Error: 'make setup-tools' must be run as root (or with sudo)."; \
		exit 1; \
	fi
	@bash scripts/06_setup_tools.sh

resolv:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo "[-] Error: 'make resolv' must be run as root (or with sudo)."; \
		exit 1; \
	fi
	@systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
	@systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
	@if [ -f /etc/dhcpcd.conf ] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then echo "nohook resolv.conf" >> /etc/dhcpcd.conf; fi
	@chattr -i /etc/resolv.conf 2>/dev/null || true
	@[ -L /etc/resolv.conf ] && rm -f /etc/resolv.conf || true
	@printf "search lps.ufrj.br\nnameserver 127.0.0.1\nnameserver 1.1.1.1\nnameserver 8.8.8.8\n" > /etc/resolv.conf
	@chmod 0644 /etc/resolv.conf
	@chattr +i /etc/resolv.conf 2>/dev/null || true
	@echo "[✔] Persistent /etc/resolv.conf configured and locked (chattr +i)."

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
