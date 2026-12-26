from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict


def _parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        if "${" not in val:
            values[key.strip()] = val
    return values


def _bool_env(raw: str, default: bool = True) -> bool:
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


@dataclass(frozen=True)
class ZoneDef:
    zone: str
    filename: str
    kind: str  # "forward" | "reverse"
    subnet: str | None = None
    prefix: str | None = None  # e.g. "146.164.147."


@dataclass(frozen=True)
class Settings:
    api_key: str
    api_bind: str = "0.0.0.0"
    api_port: int = 8082
    enable_docs: bool = True
    domain_name: str = "lps.ufrj.br"
    zone_dir: str = "/etc/bind/zones"
    named_conf: str = "/etc/bind/named.conf"
    state_dir: str = "/var/lib/lps-domain"
    revisions_dir: str = "/var/backups/lps-domain/revisions"
    lock_file: str = "/run/lps-domain-api.lock"

    @property
    def managed_zones(self) -> tuple[ZoneDef, ...]:
        return (
            ZoneDef(
                zone=self.domain_name,
                filename=f"db.{self.domain_name}",
                kind="forward",
                subnet=None,
                prefix=None,
            ),
            ZoneDef(
                zone="147.164.146.in-addr.arpa",
                filename="db.147.164.146",
                kind="reverse",
                subnet="146.164.147.0/24",
                prefix="146.164.147.",
            ),
            ZoneDef(
                zone="1.1.10.in-addr.arpa",
                filename="db.1.1.10",
                kind="reverse",
                subnet="10.1.1.0/24",
                prefix="10.1.1.",
            ),
        )

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "Settings":
        file_vals: Dict[str, str] = {}
        if env_file is not None:
            file_vals = _parse_env_file(env_file)
        else:
            for candidate in (Path("/etc/lps-domain/.env"), Path("config.env")):
                if candidate.is_file():
                    file_vals = _parse_env_file(candidate)
                    break

        def get(name: str, default: str = "") -> str:
            return os.environ.get(name, file_vals.get(name, default))

        return cls(
            api_key=get("DOMAIN_API_KEY", "").strip(),
            api_bind=get("DOMAIN_API_BIND", "0.0.0.0").strip() or "0.0.0.0",
            api_port=int(get("DOMAIN_API_PORT", "8082") or "8082"),
            enable_docs=_bool_env(get("DOMAIN_API_ENABLE_DOCS", "true"), default=True),
            domain_name=get("DOMAIN_NAME", "lps.ufrj.br").strip() or "lps.ufrj.br",
            zone_dir=get("ZONE_DIR", "/etc/bind/zones").strip() or "/etc/bind/zones",
            named_conf=get("NAMED_CONF", "/etc/bind/named.conf").strip() or "/etc/bind/named.conf",
            state_dir=get("DOMAIN_STATE_DIR", "/var/lib/lps-domain").strip() or "/var/lib/lps-domain",
            revisions_dir=get("DOMAIN_REVISIONS_DIR", "/var/backups/lps-domain/revisions").strip()
            or "/var/backups/lps-domain/revisions",
            lock_file=get("DOMAIN_API_LOCK_FILE", "/run/lps-domain-api.lock").strip()
            or "/run/lps-domain-api.lock",
        )
