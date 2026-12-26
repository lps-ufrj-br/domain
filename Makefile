# ==============================================================================
# Makefile for LPS Domain DNS Server (BIND9 + Headless REST API)
# Target OS: Debian GNU/Linux 13 (Trixie)
# ==============================================================================

SHELL := /bin/bash
.DEFAULT_GOAL := help

SCRIPTS_DIR := scripts
ENV_FILE := config.env

# ANSI Color Codes
C_RESET  := \033[0m
C_RED    := \033[31m
C_GREEN  := \033[32m
C_YELLOW := \033[33m
C_BLUE   := \033[34m
C_PURPLE := \033[35m
C_CYAN   := \033[36m

.PHONY: help check-root config install update api-install tools status logs check audit reload resolv test-unit test clean

help:
	@echo "=============================================================================="
	@echo "🌐 LPS Domain DNS Server (BIND9 + REST API) - Debian 13 (Trixie)"
	@echo "=============================================================================="
	@echo "🚀 Main Operations:"
	@printf "  $(C_CYAN)%-18s$(C_RESET) %s\n" "install" "Fresh server setup (config -> network -> BIND9 -> zones -> security -> API -> CLI)"
	@printf "  $(C_CYAN)%-18s$(C_RESET) %s\n" "update" "Safe in-place upgrade on running servers (API + CLI + UFW only; preserves zones!)"
	@printf "  $(C_CYAN)%-18s$(C_RESET) %s\n" "config" "Interactive config.env + DOMAIN_API_KEY / token.key setup"
	@printf "  $(C_CYAN)%-18s$(C_RESET) %s\n" "api-install" "Deploy/update FastAPI server (/opt/lps-domain-api) & systemd unit"
	@printf "  $(C_CYAN)%-18s$(C_RESET) %s\n" "tools" "Deploy/update domain-dns CLI to /usr/local/sbin"
	@echo ""
	@echo "🔧 Operations & Validation:"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "status" "Show bind9 and lps-domain-api status + /health check"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "logs" "Follow lps-domain-api systemd journal logs"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "check" "Run named-checkconf, named-checkzone & A<->PTR audit via domain-dns"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "reload" "Soft-reload BIND9 zones via rndc reload"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "resolv" "Lock persistent static /etc/resolv.conf (chattr +i)"
	@printf "  $(C_PURPLE)%-18s$(C_RESET) %s\n" "test-unit" "Run server & SDK pytest suites locally (no live BIND9 needed)"
	@printf "  $(C_PURPLE)%-18s$(C_RESET) %s\n" "test" "Run full end-to-end validation in a Debian 13 Docker container"
	@printf "  $(C_BLUE)%-18s$(C_RESET) %s\n" "clean" "Clean temporary files and caches"
	@echo ""
	@echo "🧰 Installed CLI Examples (/usr/local/sbin/domain-dns):"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns health"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns list --filter caloba"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns add worknode12 146.164.147.112 --stage"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns changes && sudo domain-dns commit -m 'Add worknode12'"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns ipam 146.164.147.0/24"
	@printf "  $(C_GREEN)%s$(C_RESET)\n" "sudo domain-dns audit"
	@echo "=============================================================================="

check-root:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo -e "$(C_RED)❌ Error: This target must be executed as root (or via sudo).$(C_RESET)"; \
		exit 1; \
	fi

config:
	@bash $(SCRIPTS_DIR)/00_configure_env.sh

install: check-root
	@bash $(SCRIPTS_DIR)/00_configure_env.sh
	@bash $(SCRIPTS_DIR)/01_setup_network.sh
	@bash $(SCRIPTS_DIR)/02_install_base.sh
	@bash $(SCRIPTS_DIR)/03_install_bind.sh
	@bash $(SCRIPTS_DIR)/04_configure_zones.sh
	@bash $(SCRIPTS_DIR)/05_configure_security.sh
	@bash $(SCRIPTS_DIR)/06_install_api_server.sh
	@bash $(SCRIPTS_DIR)/07_setup_tools.sh
	@echo ""
	@echo "=============================================================================="
	@echo "🎉 LPS Domain DNS Server + REST API installed successfully!"
	@echo "   API Key saved to ./token.key (chmod 600) — copy it into apps/membership."
	@echo "   Run 'sudo domain-dns health' or 'sudo make status' to verify."
	@echo "=============================================================================="

update: check-root
	@echo "=============================================================================="
	@echo "🔄 Safe In-Place Update (REST API + CLI + UFW — preserves live /etc/bind/zones)"
	@echo "=============================================================================="
	@EXISTING_KEY=""; \
	[ -r /etc/lps-domain/.env ] && EXISTING_KEY=$$(awk -F'=' '/^DOMAIN_API_KEY=/ {sub(/^[^=]*=/, ""); gsub(/^["'\'']|["'\'']$$/, ""); print; exit}' /etc/lps-domain/.env 2>/dev/null || true); \
	[ -z "$$EXISTING_KEY" ] && [ -r $(ENV_FILE) ] && EXISTING_KEY=$$(bash -c 'source $(ENV_FILE); echo "$${DOMAIN_API_KEY:-}"' 2>/dev/null || true); \
	[ -z "$$EXISTING_KEY" ] && [ -r token.key ] && EXISTING_KEY=$$(tr -d '\r\n' < token.key 2>/dev/null || true); \
	if [ -z "$$EXISTING_KEY" ]; then \
		echo "🔑 No DOMAIN_API_KEY detected yet — launching initial configuration wizard..."; \
		bash $(SCRIPTS_DIR)/00_configure_env.sh; \
	else \
		echo "ℹ️  Existing DOMAIN_API_KEY preserved (run 'sudo make config' to reconfigure or rotate key)."; \
	fi
	@bash $(SCRIPTS_DIR)/05_configure_security.sh
	@bash $(SCRIPTS_DIR)/06_install_api_server.sh
	@bash $(SCRIPTS_DIR)/07_setup_tools.sh
	@echo "🩺 Waiting for lps-domain-api health check (http://127.0.0.1:8082/health)..."
	@READY=0; \
	for i in $$(seq 1 10); do \
		if curl -fsS http://127.0.0.1:8082/health >/dev/null 2>&1; then READY=1; break; fi; \
		sleep 1; \
	done; \
	if [ "$$READY" -eq 1 ]; then \
		/usr/local/sbin/domain-dns health || true; \
	else \
		echo "⚠️  lps-domain-api did not answer /health within 10s (check: sudo make logs)."; \
	fi
	@echo "=============================================================================="
	@echo "✅ Safe update complete! Production BIND9 zones were NOT modified."
	@echo "=============================================================================="

api-install: check-root
	@bash $(SCRIPTS_DIR)/06_install_api_server.sh

tools: check-root
	@bash $(SCRIPTS_DIR)/07_setup_tools.sh

status:
	@systemctl status bind9 --no-pager 2>/dev/null || systemctl status named --no-pager || true
	@systemctl status lps-domain-api --no-pager || true
	@echo ""
	@echo "--- REST API /health ---"
	@curl -fsS http://127.0.0.1:8082/health 2>/dev/null || echo "lps-domain-api not reachable on 127.0.0.1:8082"
	@echo ""

logs:
	@journalctl -u lps-domain-api -f

check audit:
	@domain-dns audit

reload: check-root
	@rndc reload || systemctl reload bind9 || systemctl reload named

resolv: check-root
	@systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
	@systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
	@if [ -f /etc/dhcpcd.conf ] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then echo "nohook resolv.conf" >> /etc/dhcpcd.conf; fi
	@chattr -i /etc/resolv.conf 2>/dev/null || true
	@[ -L /etc/resolv.conf ] && rm -f /etc/resolv.conf || true
	@printf "search lps.ufrj.br\nnameserver 127.0.0.1\nnameserver 1.1.1.1\nnameserver 8.8.8.8\n" > /etc/resolv.conf
	@chmod 0644 /etc/resolv.conf
	@chattr +i /etc/resolv.conf 2>/dev/null || true
	@echo "✅ Persistent /etc/resolv.conf configured and locked (chattr +i)."

test-unit:
	@PYTHONPATH=server python3 -m pytest server/tests -v
	@PYTHONPATH=api python3 -m pytest api/tests -v

test:
	@bash tests/test_in_docker.sh

clean:
	@rm -rf /tmp/test-domain* .pytest_cache server/.pytest_cache api/.pytest_cache api/*.egg-info
