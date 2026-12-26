# LPS Domain Client SDK & CLI (`api/`)

Portable Python SDK (`lps-domain-api` / `domain_api`) and Typer/Rich CLI (`domain-dns`) for the **LPS Domain BIND9 REST Server** (`server/`).

---

## Installation (for `apps/membership` or external tools)

```text
# requirements.txt
lps-domain-api @ git+https://github.com/lps-ufrj-br/domain.git@v1.0.0#subdirectory=api
```

Or locally in editable mode:

```bash
pip install -e ./api
```

---

## CLI Examples (`domain-dns`)

```bash
# Service health & SOA serials
sudo domain-dns health

# List / filter DNS records
sudo domain-dns list --filter caloba
sudo domain-dns list --type CNAME --json

# Add host immediately (auto-syncs reverse PTR, bumps SOA, validates & reloads BIND9)
sudo domain-dns add worknode12 146.164.147.112 --comment "Compute node 12"

# Transactional workflow (Stage -> Diff -> Commit -> Rollback)
sudo domain-dns add gpu-node09 146.164.147.189 --cname gpu9 --stage
sudo domain-dns changes
sudo domain-dns commit -m "Add gpu-node09 and alias"
sudo domain-dns revisions
sudo domain-dns rollback <rev_id>

# IPAM occupancy & next free IP
sudo domain-dns ipam 146.164.147.0/24
sudo domain-dns ipam 10.1.1.0/24

# Consistency audit (named-checkconf + named-checkzone + A<->PTR) & live dig
sudo domain-dns audit
sudo domain-dns lookup auth-server

# Sync live production zone files back into local Git repo when ready
sudo domain-dns export-repo --dest ./files/bind/zones
```

---

## Python SDK Example

```python
from domain_api import DomainAPIClient

with DomainAPIClient("http://146.164.147.2:8082", api_key="<token.key>") as client:
    ipam = client.get_subnet_ipam("146.164.147.0/24")
    client.create_record(name="new-node", value=ipam.next_free_ip, comment="Auto-allocated")
    changes = client.get_changes()
    print(changes.diffs["db.lps.ufrj.br"])
    client.commit_changes("Provision new-node", author="admin")
```
