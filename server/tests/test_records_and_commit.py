from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import FakeBindBackend


def test_stage_diff_validate_commit_and_rollback(
    client: TestClient,
    auth_headers: dict[str, str],
    zones_dir: Path,
    fake_backend: FakeBindBackend,
) -> None:
    # 1. Stage a new A record with automatic PTR sync + CNAME alias
    create_resp = client.post(
        "/api/v1/records",
        headers=auth_headers,
        json={
            "zone": "lps.ufrj.br",
            "name": "gpu-node09",
            "type": "A",
            "value": "146.164.147.189",
            "comment": "A100 compute node",
            "sync_ptr": True,
            "cname_aliases": ["gpu9"],
            "auto_commit": False,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["staged"] is True
    assert created["committed"] is False
    assert created["synced_ptr_zone"] == "147.164.146.in-addr.arpa"
    assert created["created_cnames"] == ["gpu9"]
    assert created["pending_changes"] == 3  # A + CNAME + PTR

    # Live file MUST NOT have changed yet!
    assert "gpu-node09" not in (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8")

    # 2. Inspect pending changes & unified diffs
    changes = client.get("/api/v1/changes", headers=auth_headers).json()
    assert changes["total"] == 3
    assert "db.lps.ufrj.br" in changes["diffs"]
    assert "db.147.164.146" in changes["diffs"]
    assert "+gpu-node09" in changes["diffs"]["db.lps.ufrj.br"]
    assert "189" in changes["diffs"]["db.147.164.146"]

    # 3. Dry-run validate
    val = client.post("/api/v1/changes/validate", headers=auth_headers).json()
    assert val["valid"] is True

    # 4. Commit changes
    commit_resp = client.post(
        "/api/v1/changes/commit",
        headers=auth_headers,
        json={"message": "Add gpu-node09 with PTR and alias", "author": "joao.pinto"},
    )
    assert commit_resp.status_code == 200, commit_resp.text
    committed = commit_resp.json()
    assert committed["reloaded"] is True
    assert fake_backend.reload_calls == 1
    rev_id = committed["revision"]["rev_id"]

    # Production zone files MUST now contain gpu-node09 and PTR 189
    assert "gpu-node09" in (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8")
    assert "gpu-node09.lps.ufrj.br." in (zones_dir / "db.147.164.146").read_text(encoding="utf-8")

    # Draft is cleared
    assert client.get("/api/v1/changes", headers=auth_headers).json()["total"] == 0

    # 5. Rollback to pre-revision state
    rb_resp = client.post(f"/api/v1/revisions/{rev_id}/rollback?author=joao.pinto", headers=auth_headers)
    assert rb_resp.status_code == 200, rb_resp.text
    assert rb_resp.json()["revision"]["rolled_back_from"] == rev_id
    assert "gpu-node09" not in (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8")
    assert "gpu-node09.lps.ufrj.br." not in (zones_dir / "db.147.164.146").read_text(encoding="utf-8")


def test_auto_rollback_when_rndc_reload_fails(
    client: TestClient,
    auth_headers: dict[str, str],
    zones_dir: Path,
    fake_backend: FakeBindBackend,
) -> None:
    original_fwd = (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8")
    fake_backend.fail_next_reload = True

    resp = client.post(
        "/api/v1/records",
        headers=auth_headers,
        json={
            "zone": "lps.ufrj.br",
            "name": "broken-reload-host",
            "type": "A",
            "value": "146.164.147.199",
            "auto_commit": True,
        },
    )
    assert resp.status_code == 500
    assert resp.json()["error_code"] == "BIND_RELOAD_ERROR"
    # Live file MUST be restored verbatim
    assert (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8") == original_fwd


def test_auto_commit_update_and_delete_with_ptr(
    client: TestClient,
    auth_headers: dict[str, str],
    zones_dir: Path,
) -> None:
    created = client.post(
        "/api/v1/records",
        headers=auth_headers,
        json={
            "zone": "lps.ufrj.br",
            "name": "worknode240",
            "type": "A",
            "value": "10.1.1.240",
            "auto_commit": True,
        },
    ).json()
    rec_id = created["record"]["id"]
    assert created["committed"] is True
    assert "worknode240.lps.ufrj.br." in (zones_dir / "db.1.1.10").read_text(encoding="utf-8")

    # Update IP -> 10.1.1.241 (moves PTR from 240 to 241)
    upd = client.patch(
        f"/api/v1/records/{rec_id}",
        headers=auth_headers,
        json={"value": "10.1.1.241", "auto_commit": True},
    )
    assert upd.status_code == 200, upd.text
    new_id = upd.json()["record"]["id"]
    rev10 = (zones_dir / "db.1.1.10").read_text(encoding="utf-8")
    assert "241" in rev10 and "worknode240.lps.ufrj.br." in rev10

    # Delete record -> also removes PTR 241
    dl = client.delete(f"/api/v1/records/{new_id}?auto_commit=true", headers=auth_headers)
    assert dl.status_code == 200
    assert "worknode240" not in (zones_dir / "db.lps.ufrj.br").read_text(encoding="utf-8")
    assert "worknode240.lps.ufrj.br." not in (zones_dir / "db.1.1.10").read_text(encoding="utf-8")
