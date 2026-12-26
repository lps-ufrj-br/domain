from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.service import DomainService
from tests.conftest import FakeBindBackend


def test_health_public_and_api_key_enforced(client: TestClient, api_key: str) -> None:
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"
    assert h.json()["zones_total"] == 3

    assert client.get("/api/v1/zones").status_code == 401
    assert client.get("/api/v1/zones", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/v1/zones", headers={"Authorization": f"Bearer {api_key}"}).status_code == 200


def test_fail_closed_when_api_key_missing(
    tmp_path: Path, zones_dir: Path, fake_backend: FakeBindBackend
) -> None:
    settings = Settings(api_key="", zone_dir=str(zones_dir), state_dir=str(tmp_path / "st"))
    app = create_app(settings=settings, service=DomainService(backend=fake_backend, settings=settings))
    c = TestClient(app)
    resp = c.get("/api/v1/zones", headers={"X-API-Key": "any"})
    assert resp.status_code == 503
    assert resp.json()["error_code"] == "API_KEY_NOT_CONFIGURED"


def test_invalid_hostname_and_ipv4_rejected(client: TestClient, auth_headers: dict[str, str]) -> None:
    bad_host = client.post(
        "/api/v1/records",
        headers=auth_headers,
        json={"zone": "lps.ufrj.br", "name": "bad host;rm -rf", "type": "A", "value": "146.164.147.200"},
    )
    assert bad_host.status_code == 422

    bad_ip = client.post(
        "/api/v1/records",
        headers=auth_headers,
        json={"zone": "lps.ufrj.br", "name": "valid-host", "type": "A", "value": "999.999.1.1"},
    )
    assert bad_ip.status_code == 400
    assert bad_ip.json()["error_code"] == "INVALID_RECORD"
