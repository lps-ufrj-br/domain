from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Protocol, Tuple

from .config import Settings
from .exceptions import BindReloadError, BindUnavailableError


class DnsBackend(Protocol):
    def is_bind_running(self) -> bool: ...
    def check_conf(self) -> Tuple[bool, str]: ...
    def check_zone(self, zone: str, zone_file: Path) -> Tuple[bool, str]: ...
    def reload_bind(self) -> Tuple[bool, str]: ...
    def lookup(self, query: str, record_type: str) -> Tuple[str, List[str], Optional[float]]: ...


class SystemBindBackend:
    """Real Debian 13 BIND9 backend wrapping named-checkconf, named-checkzone, rndc, and dig."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def is_bind_running(self) -> bool:
        if shutil.which("systemctl") and not Path("/.dockerenv").exists():
            for svc in ("bind9", "named"):
                res = subprocess.run(
                    ["systemctl", "is-active", "--quiet", svc],
                    capture_output=True,
                    check=False,
                )
                if res.returncode == 0:
                    return True
        if shutil.which("pgrep"):
            res = subprocess.run(["pgrep", "-x", "named"], capture_output=True, check=False)
            return res.returncode == 0
        return False

    def check_conf(self) -> Tuple[bool, str]:
        if not shutil.which("named-checkconf"):
            raise BindUnavailableError("'named-checkconf' (bind9utils) is not installed on this host.")
        cmd = ["named-checkconf"]
        if Path(self.settings.named_conf).is_file():
            cmd.append(self.settings.named_conf)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        output = (res.stdout + "\n" + res.stderr).strip()
        return res.returncode == 0, output or "OK"

    def check_zone(self, zone: str, zone_file: Path) -> Tuple[bool, str]:
        if not shutil.which("named-checkzone"):
            raise BindUnavailableError("'named-checkzone' (bind9utils) is not installed on this host.")
        res = subprocess.run(
            ["named-checkzone", zone, str(zone_file)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        output = (res.stdout + "\n" + res.stderr).strip()
        return res.returncode == 0, output

    def reload_bind(self) -> Tuple[bool, str]:
        if shutil.which("rndc"):
            res = subprocess.run(["rndc", "reload"], capture_output=True, text=True, timeout=15, check=False)
            if res.returncode == 0:
                return True, res.stdout.strip() or "server reload successful"
            rndc_err = (res.stderr or res.stdout).strip()
        else:
            rndc_err = "rndc not installed"

        if shutil.which("systemctl") and not Path("/.dockerenv").exists():
            for svc in ("bind9", "named"):
                res2 = subprocess.run(
                    ["systemctl", "reload", svc],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if res2.returncode == 0:
                    return True, f"reloaded via systemctl ({svc})"

        raise BindReloadError(f"Failed to reload BIND9: {rndc_err}")

    def lookup(self, query: str, record_type: str) -> Tuple[str, List[str], Optional[float]]:
        if not shutil.which("dig"):
            raise BindUnavailableError("'dig' (dnsutils) is not installed on this host.")
        q = query.strip()
        rtype = record_type.strip().upper()
        if rtype == "PTR" and re.match(r"^\d+\.\d+\.\d+\.\d+$", q):
            cmd = ["dig", "@127.0.0.1", "-x", q, "+noall", "+answer", "+comments", "+stats"]
        else:
            fqdn = q if ("." in q or q == "@") else f"{q}.{self.settings.domain_name}"
            cmd = ["dig", "@127.0.0.1", fqdn, rtype, "+noall", "+answer", "+comments", "+stats"]

        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
        out = res.stdout

        status_m = re.search(r"status:\s*([A-Z]+)", out)
        status = status_m.group(1) if status_m else ("NOERROR" if res.returncode == 0 else "SERVFAIL")

        time_m = re.search(r"Query time:\s*(\d+)\s*msec", out)
        query_ms = float(time_m.group(1)) if time_m else None

        answers: List[str] = []
        for line in out.splitlines():
            s = line.strip()
            if not s or s.startswith(";"):
                continue
            answers.append(s)

        return status, answers, query_ms


def atomic_write_zone(path: Path, content: str) -> None:
    """Atomically write a zone file preserving bind ownership/permissions when possible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    prev_stat = path.stat() if path.exists() else None
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o644)
    if prev_stat is not None:
        try:
            os.chown(tmp, prev_stat.st_uid, prev_stat.st_gid)
        except PermissionError:
            pass
    os.replace(tmp, path)
