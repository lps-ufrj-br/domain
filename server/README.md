# LPS Domain REST Server (`server/`)

Native **systemd + FastAPI** headless REST service running on `ns.lps.ufrj.br` (`146.164.147.2:8082`) for transactional **BIND9** zone administration (**Stage → Diff → Validate → Commit & Rollback**), IPAM subnet occupancy, and `A ↔ PTR` auditing.

---

## Key Features

- **Native Debian 13 `systemd` service** (`/opt/lps-domain-api/.venv`, no Docker required in production).
- **Line-preserving BIND9 Zone Engine:** preserves existing comments, sections, wildcards, and SOA layout while surgically editing records.
- **Transactional Safety:** dry-run `named-checkzone` before touching `/etc/bind/zones/`, monotonic `YYYYMMDDNN` SOA serial bumping, immutable revision snapshots for 1-click rollback, and automatic rollback if `rndc reload` fails.
- **Security:** fail-closed `X-API-Key` / `Bearer`, UFW restricted to `146.164.147.0/24`, JSON audit logs to `journald`.

---

## Endpoints Summary

All `/api/v1/*` routes require `X-API-Key: <DOMAIN_API_KEY>` (or `Authorization: Bearer <DOMAIN_API_KEY>`).

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | BIND9 running status, `named-checkconf`, zone serials & pending count (public) |
| `GET` | `/api/v1/zones` | Managed zones summary (`lps.ufrj.br`, `147.164.146.in-addr.arpa`, `1.1.10.in-addr.arpa`) |
| `GET` | `/api/v1/zones/{zone}/raw` | Raw `live` or `draft` zone file content |
| `GET` | `/api/v1/records` | Filterable DNS records (`zone`, `type`, `search`, `include_draft`) |
| `POST` | `/api/v1/records` | Stage (or `auto_commit=true`) new record with optional `sync_ptr=true` & `cname_aliases` |
| `PATCH` | `/api/v1/records/{id}` | Update record value/TTL/comment (syncs PTR when IP changes) |
| `DELETE` | `/api/v1/records/{id}` | Remove record (and matching PTR if `sync_ptr=true`) |
| `GET` | `/api/v1/subnets` | List `/24` IPAM subnets with usage counts |
| `GET` | `/api/v1/subnets/{cidr}` | Full 256-slot (16×16) IPAM occupancy map + `next_free_ip` |
| `GET` | `/api/v1/changes` | Pending draft changes + unified diffs per zone |
| `POST` | `/api/v1/changes/validate` | Dry-run `named-checkzone` validation on current draft |
| `POST` | `/api/v1/changes/commit` | Atomic commit, SOA bump, snapshot, and `rndc reload` |
| `DELETE` | `/api/v1/changes` | Discard pending draft |
| `GET` | `/api/v1/revisions` | Revision history list |
| `GET` | `/api/v1/revisions/{rev_id}` | Revision details & unified diffs |
| `POST` | `/api/v1/revisions/{rev_id}/rollback` | Restore zones to pre-revision state and reload BIND9 |
| `GET` | `/api/v1/audit` | `named-checkconf` + `named-checkzone` + `A ↔ PTR` consistency audit |
| `GET` | `/api/v1/lookup` | Live `dig` query against `127.0.0.1` |

---

## Running Unit Tests

```bash
PYTHONPATH=server python3 -m pytest server/tests -v
```
