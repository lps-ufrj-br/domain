# LPS Domain DNS Server (BIND9 + Headless REST API)

[![OS](https://img.shields.io/badge/OS-Debian%2013%20Trixie-A81D33?logo=debian&logoColor=white)](https://www.debian.org/)
[![FastAPI](https://img.shields.io/badge/API-FastAPI%20%2B%20Pydantic%20v2-009688?logo=fastapi&logoColor=white)](server/README.md)
[![Runtime](https://img.shields.io/badge/Runtime-Native%20systemd%20(No%20Docker)-2E7D32)](#)
[![DNS](https://img.shields.io/badge/DNS-BIND9%20Authoritative-00599C)](#)
[![CLI](https://img.shields.io/badge/CLI-Typer%20%2B%20Rich-3776AB?logo=python&logoColor=white)](api/README.md)

Automated installation and transactional REST API control plane for the authoritative **BIND9** Domain Name Server (`ns.lps.ufrj.br` / `146.164.147.2`) of the **LPS / Caloba** cluster.

Manages forward (`lps.ufrj.br`) and reverse (`147.164.146.in-addr.arpa`, `1.1.10.in-addr.arpa`) zones through a **native `systemd` headless FastAPI service** (`lps-domain-api.service` on `8082/tcp`) with **Stage → Diff → Validate (`named-checkzone`) → Commit & Rollback (`rndc reload`)**, consumed by both the local CLI (`domain-dns`) and the **`apps/membership`** web portal (Admin DNS/IPAM tab).

> **Does it require Docker?** **No.** In production, `bind9` and `lps-domain-api.service` run natively on Debian 13 using `/opt/lps-domain-api/.venv`. Docker is only used optionally for the E2E test target (`make test`).

---

## Architecture

```
  Mode 1 (Local CLI on ns.lps.ufrj.br)     Mode 2 (Remote REST — apps/membership)
  $ sudo domain-dns add node12 10.1.1.90   DomainAPIClient("http://146.164.147.2:8082", api_key)
                │                                            │
                └────────────────────┬───────────────────────┘
                                     ▼  X-API-Key + UFW (146.164.147.0/24)
                 ┌───────────────────────────────────────────┐
                 │  lps-domain-api.service (FastAPI :8082)   │
                 │  Stage -> Diff -> Checkzone -> Commit     │
                 │  Snapshots + Auto-Rollback + IPAM 16x16   │
                 ├─────────────────────┬─────────────────────┤
                 │ /etc/bind/zones/    │ BIND9 (named/rndc)  │
                 │ db.lps.ufrj.br      │ named-checkzone     │
                 │ db.147.164.146      │ rndc reload / dig   │
                 │ db.1.1.10           │                     │
                 └─────────────────────┴─────────────────────┘
```

- **Server (`server/`):** Native `systemd` headless FastAPI service (`/opt/lps-domain-api`). See [server/README.md](server/README.md).
- **Client SDK & CLI (`api/`):** Portable `lps-domain-api` Python package (`DomainAPIClient`, Pydantic v2 models) and `domain-dns` CLI. See [api/README.md](api/README.md).
- **Specification:** Full technical and API specification in [SPEC_APP.md](SPEC_APP.md).

---

## Installation & Safe Production Upgrades

### Fresh Debian 13 Server (`make install`)

```bash
git clone https://github.com/lps-ufrj-br/domain.git
cd domain
sudo make install
```

During `sudo make install`, `scripts/00_configure_env.sh` generates `DOMAIN_API_KEY`, saves hardened credentials to `/etc/lps-domain/.env` (`chmod 600`), and writes `./token.key` (`chmod 600`, gitignored) so you can paste it into **`apps/membership` → Admin → Integrations → DNS (`domain_api`)**.

### Safe In-Place Update on Running Production Server (`make update`)

If `ns.lps.ufrj.br` is already running in production with live BIND9 zones, **do not run `make install`**. Use `sudo make update`, which updates only `config.env`/`token.key`, UFW (`8082/tcp`), `lps-domain-api.service`, and `domain-dns` **without touching `/etc/bind/zones/db.*` or host networking**:

```bash
git pull
sudo make update
sudo make status
```

---

## CLI Manual (`domain-dns`)

| Command | Description |
| :--- | :--- |
| `domain-dns health` | Show BIND9 status, `named-checkconf`, zone SOA serials, and pending draft count |
| `domain-dns list` | List DNS records (`-f/--filter`, `--zone`, `-t/--type`, `--live-only`, `--json`) |
| `domain-dns add <host> <val>` | Add a record (`-t`, `--cname`, `--comment`, `--no-ptr`, `--stage`, `-m`) |
| `domain-dns remove <host\|id>` | Remove a record and its matching PTR (`--no-ptr`, `--stage`, `-m`) |
| `domain-dns changes` | Inspect staged draft operations and unified diffs across zones |
| `domain-dns commit -m "..."` | Validate draft (`named-checkzone`), bump SOA serials, snapshot, write & `rndc reload` |
| `domain-dns discard` | Discard all pending changes in draft |
| `domain-dns revisions` | List historical commit snapshots |
| `domain-dns rollback <rev_id>` | Roll back zones to state before a revision and reload BIND9 |
| `domain-dns ipam <cidr>` | Show IPAM occupancy & next free IP (`146.164.147.0/24` or `10.1.1.0/24`) |
| `domain-dns audit` (`check`) | Run `named-checkconf`, `named-checkzone`, and `A ↔ PTR` consistency audit |
| `domain-dns lookup <query>` | Run live `dig` query against `127.0.0.1` |
| `domain-dns export-repo` | Copy live production zone files into `./files/bind/zones` for manual Git commit |

```bash
# Quick transactional workflow
sudo domain-dns add worknode12 146.164.147.112 --comment "Compute node 12" --stage
sudo domain-dns changes
sudo domain-dns commit -m "Add worknode12 with reverse PTR"

# Instant add (auto-commit) & rollback if needed
sudo domain-dns add gpu-test 10.1.1.95
sudo domain-dns revisions
sudo domain-dns rollback <rev_id>

# Check IPAM free IPs and audit A<->PTR consistency
sudo domain-dns ipam 146.164.147.0/24
sudo domain-dns audit
```

---

## REST API & Python SDK (`lps-domain-api`)

- **Base URL:** `http://146.164.147.2:8082` (Swagger UI: `/docs` on internal LAN `146.164.147.0/24`)
- **Auth:** `X-API-Key: <DOMAIN_API_KEY>` (or `Authorization: Bearer <DOMAIN_API_KEY>`) on all `/api/v1/*` routes.

```bash
export DOMAIN_API_URL="http://146.164.147.2:8082"
export DOMAIN_API_KEY="$(cat token.key)"

# Stage a new host + PTR
curl -s -X POST "${DOMAIN_API_URL}/api/v1/records" \
  -H "X-API-Key: ${DOMAIN_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"name": "worknode12", "type": "A", "value": "146.164.147.112", "sync_ptr": true}' | jq .

# Preview unified diff
curl -s "${DOMAIN_API_URL}/api/v1/changes" -H "X-API-Key: ${DOMAIN_API_KEY}" | jq .

# Commit & reload BIND9
curl -s -X POST "${DOMAIN_API_URL}/api/v1/changes/commit" \
  -H "X-API-Key: ${DOMAIN_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"message": "Add worknode12", "author": "admin"}' | jq .
```

Install the portable SDK in `apps/membership` (Single Source of Truth — never copy files):

```text
# requirements.txt
lps-domain-api @ git+https://github.com/lps-ufrj-br/domain.git@v1.0.0#subdirectory=api
```

---

## Common Makefile Commands

```bash
make help             # Show all targets and CLI examples
sudo make update      # Safe in-place update on production servers (API + CLI + UFW only)
sudo make config      # Re-run interactive config.env / token.key assistant
sudo make api-install # Update FastAPI server and restart lps-domain-api.service
sudo make tools       # Update domain-dns CLI
sudo make status      # Show bind9, lps-domain-api & GET /health
sudo make logs        # Follow lps-domain-api journald logs
sudo make check       # Run BIND9 + A<->PTR audit
make test-unit        # Run server & SDK pytest suites locally (no Docker/BIND needed)
make test             # Run full Debian 13 Docker E2E test (requires Docker)
```
