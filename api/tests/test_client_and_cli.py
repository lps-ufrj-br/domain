from __future__ import annotations

import json
from typing import Any, Dict

import httpx
from typer.testing import CliRunner

from domain_api import cli as domain_cli
from domain_api.client import DomainAPIClient
from domain_api.exceptions import DomainAPIError


def _mock_transport(routes: Dict[tuple[str, str], tuple[int, Any]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        key = (request.method, request.url.path)
        if key not in routes:
            return httpx.Response(404, json={"error_code": "NOT_FOUND", "detail": f"No mock for {key}"})
        code, body = routes[key]
        return httpx.Response(code, json=body)

    return httpx.MockTransport(handler)


def test_sdk_stage_commit_and_ipam() -> None:
    transport = _mock_transport(
        {
            ("GET", "/health"): (
                200,
                {
                    "status": "ok",
                    "bind_running": True,
                    "named_checkconf_ok": True,
                    "zones_total": 3,
                    "records_total": 140,
                    "pending_changes": 0,
                    "zones": [],
                },
            ),
            ("POST", "/api/v1/records"): (
                201,
                {
                    "record": {
                        "id": "abc123456789",
                        "zone": "lps.ufrj.br",
                        "name": "node12",
                        "type": "A",
                        "value": "146.164.147.112",
                        "ptr_status": "OK",
                        "draft_state": "ADDED",
                    },
                    "staged": True,
                    "committed": False,
                    "synced_ptr_zone": "147.164.146.in-addr.arpa",
                    "created_cnames": [],
                    "pending_changes": 2,
                },
            ),
            ("POST", "/api/v1/changes/commit"): (
                200,
                {
                    "revision": {
                        "rev_id": "20261226_170000_deadbe",
                        "author": "admin",
                        "message": "Add node12",
                        "affected_zones": ["lps.ufrj.br", "147.164.146.in-addr.arpa"],
                        "serials_after": {"lps.ufrj.br": "2026122600"},
                        "changes_count": 2,
                    },
                    "reloaded": True,
                    "reload_output": "server reload successful",
                },
            ),
            ("GET", "/api/v1/subnets/146.164.147.0/24"): (
                200,
                {
                    "cidr": "146.164.147.0/24",
                    "reverse_zone": "147.164.146.in-addr.arpa",
                    "total_ips": 256,
                    "used_count": 40,
                    "free_count": 214,
                    "conflict_count": 4,
                    "next_free_ip": "146.164.147.10",
                    "slots": [],
                },
            ),
        }
    )

    with DomainAPIClient("http://mock.local:8082", api_key="k", transport=transport) as client:
        assert client.health().status == "ok"
        res = client.create_record(name="node12", value="146.164.147.112", auto_commit=False)
        assert res.staged is True and res.pending_changes == 2
        commit = client.commit_changes("Add node12")
        assert commit.reloaded is True
        ipam = client.get_subnet_ipam("146.164.147.0/24")
        assert ipam.next_free_ip == "146.164.147.10"


def test_sdk_error_handling() -> None:
    transport = _mock_transport(
        {("POST", "/api/v1/changes/commit"): (400, {"error_code": "EMPTY_DRAFT", "detail": "No pending changes."})}
    )
    with DomainAPIClient("http://mock.local:8082", api_key="k", transport=transport) as client:
        try:
            client.commit_changes("empty")
            assert False, "Expected DomainAPIError"
        except DomainAPIError as exc:
            assert exc.status_code == 400
            assert exc.error_code == "EMPTY_DRAFT"


def test_cli_list_and_ipam(monkeypatch) -> None:
    transport = _mock_transport(
        {
            ("GET", "/api/v1/records"): (
                200,
                {
                    "total": 1,
                    "pending_changes": 0,
                    "records": [
                        {
                            "id": "112233445566",
                            "zone": "lps.ufrj.br",
                            "name": "auth-server",
                            "type": "A",
                            "value": "146.164.147.3",
                            "ptr_status": "OK",
                        }
                    ],
                },
            )
        }
    )
    monkeypatch.setattr(
        domain_cli,
        "_make_client",
        lambda _u, _k: DomainAPIClient("http://mock.local:8082", api_key="k", transport=transport),
    )

    runner = CliRunner()
    out = runner.invoke(domain_cli.app, ["list", "--json"])
    assert out.exit_code == 0, out.output
    data = json.loads(out.output)
    assert data["total"] == 1
    assert data["records"][0]["name"] == "auth-server"
