from __future__ import annotations

import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.exceptions import BindReloadError
from app.main import create_app
from app.service import DomainService

REAL_ZONES_SRC = Path(__file__).resolve().parents[2] / "files" / "bind" / "zones"


class FakeBindBackend:
    """In-memory mock for named-checkconf, named-checkzone, rndc reload, and dig."""

    def __init__(self) -> None:
        self.running = True
        self.conf_ok = True
        self.fail_zone_check: Optional[str] = None
        self.fail_next_reload = False
        self.reload_calls = 0

    def is_bind_running(self) -> bool:
        return self.running

    def check_conf(self) -> Tuple[bool, str]:
        return self.conf_ok, "OK" if self.conf_ok else "syntax error in named.conf"

    def check_zone(self, zone: str, zone_file: Path) -> Tuple[bool, str]:
        if self.fail_zone_check == zone:
            return False, f"zone {zone}: simulated named-checkzone syntax error"
        if not zone_file.is_file():
            return False, f"zone file missing: {zone_file}"
        return True, f"zone {zone}/IN: loaded serial OK"

    def reload_bind(self) -> Tuple[bool, str]:
        if self.fail_next_reload:
            self.fail_next_reload = False
            raise BindReloadError("Simulated rndc reload failure")
        self.reload_calls += 1
        return True, "server reload successful"

    def lookup(self, query: str, record_type: str) -> Tuple[str, List[str], Optional[float]]:
        return "NOERROR", [f"{query}. 7200 IN {record_type.upper()} 146.164.147.3"], 1.0


@pytest.fixture()
def fake_backend() -> FakeBindBackend:
    return FakeBindBackend()


@pytest.fixture()
def api_key() -> str:
    return "test-domain-api-key-0123456789abcdef"


@pytest.fixture()
def zones_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "zones"
    shutil.copytree(REAL_ZONES_SRC, dst)
    return dst


@pytest.fixture()
def client(tmp_path: Path, zones_dir: Path, fake_backend: FakeBindBackend, api_key: str) -> TestClient:
    settings = Settings(
        api_key=api_key,
        zone_dir=str(zones_dir),
        state_dir=str(tmp_path / "state"),
        revisions_dir=str(tmp_path / "revisions"),
        lock_file=str(tmp_path / "lps-domain.lock"),
    )
    svc = DomainService(backend=fake_backend, settings=settings)
    app = create_app(settings=settings, service=svc)
    return TestClient(app)


@pytest.fixture()
def auth_headers(api_key: str) -> Dict[str, str]:
    return {"X-API-Key": api_key}
