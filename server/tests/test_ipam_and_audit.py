from __future__ import annotations

from fastapi.testclient import TestClient


def test_subnets_ipam_256_slots(client: TestClient, auth_headers: dict[str, str]) -> None:
    lst = client.get("/api/v1/subnets", headers=auth_headers)
    assert lst.status_code == 200
    assert lst.json()["total"] == 2

    ipam = client.get("/api/v1/subnets/146.164.147.0/24", headers=auth_headers)
    assert ipam.status_code == 200
    data = ipam.json()
    assert data["total_ips"] == 256
    assert len(data["slots"]) == 256
    assert data["next_free_ip"].startswith("146.164.147.")

    slot3 = data["slots"][3]
    assert slot3["ip"] == "146.164.147.3"
    assert "auth-server" in slot3["hostnames"]
    assert slot3["status"] == "USED"
    assert slot3["ptr_ok"] is True


def test_audit_detects_missing_trailing_dot_in_real_zone(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.get("/api/v1/audit", headers=auth_headers)
    assert resp.status_code == 200
    audit = resp.json()
    codes = {f["code"] for f in audit["findings"]}
    # Real db.147.164.146 has fingerprint/printer01..03 without trailing dot!
    assert "PTR_MISSING_TRAILING_DOT" in codes


def test_lookup_endpoint(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.get("/api/v1/lookup?q=auth-server&type=A", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "NOERROR"
    assert len(data["answers"]) == 1
