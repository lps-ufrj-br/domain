from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .exceptions import DomainAPIError
from .models import (
    AuditResponse,
    CommitResponse,
    DiscardResponse,
    HealthResponse,
    LookupResponse,
    PendingChangesResponse,
    RecordListResponse,
    RecordMutationResponse,
    RevisionDetailResponse,
    RevisionListResponse,
    SubnetIpamResponse,
    SubnetListResponse,
    ValidateResponse,
    ZoneListResponse,
    ZoneRawResponse,
)

DEFAULT_API_URL = "http://127.0.0.1:8082"


def load_client_env() -> Dict[str, str]:
    """Load DOMAIN_API_URL and DOMAIN_API_KEY defaults from /etc/lps-domain/.env or ./config.env."""
    env_vars: Dict[str, str] = {}
    for candidate in (Path("/etc/lps-domain/.env"), Path("config.env")):
        if candidate.is_file():
            for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if "${" not in v:
                    env_vars.setdefault(k.strip(), v)
    if not env_vars.get("DOMAIN_API_KEY") and Path("token.key").is_file():
        env_vars["DOMAIN_API_KEY"] = Path("token.key").read_text(encoding="utf-8").strip()
    return env_vars


class DomainAPIClient:
    """Synchronous HTTP client for the LPS Domain BIND9 REST API."""

    def __init__(
        self,
        base_url: str = DEFAULT_API_URL,
        api_key: str = "",
        *,
        timeout: float = 30.0,
        verify_tls: bool = True,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        headers: Dict[str, str] = {"Accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=timeout,
            verify=verify_tls,
            transport=transport,
        )

    @classmethod
    def from_env(
        cls,
        *,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 30.0,
    ) -> "DomainAPIClient":
        defaults = load_client_env()
        resolved_url = api_url or os.environ.get("DOMAIN_API_URL") or defaults.get("DOMAIN_API_URL") or DEFAULT_API_URL
        resolved_key = api_key or os.environ.get("DOMAIN_API_KEY") or defaults.get("DOMAIN_API_KEY") or ""
        return cls(base_url=resolved_url, api_key=resolved_key, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "DomainAPIClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Any:
        try:
            resp = self._client.request(method, path, params=params, json=json_body)
        except httpx.HTTPError as exc:
            raise DomainAPIError(
                f"Unable to reach Domain API at {self.base_url}: {exc}",
                error_code="CONNECTION_ERROR",
            ) from exc

        if resp.status_code >= 400:
            error_code = "HTTP_ERROR"
            detail = resp.text.strip() or resp.reason_phrase
            try:
                err_json = resp.json()
                if isinstance(err_json, dict):
                    error_code = str(err_json.get("error_code", error_code))
                    detail = str(err_json.get("detail", detail))
            except ValueError:
                pass
            raise DomainAPIError(detail, status_code=resp.status_code, error_code=error_code, detail=detail)

        return resp.json()

    def health(self) -> HealthResponse:
        return HealthResponse.model_validate(self._request("GET", "/health"))

    def list_zones(self) -> ZoneListResponse:
        return ZoneListResponse.model_validate(self._request("GET", "/api/v1/zones"))

    def get_zone_raw(self, zone: str, *, view: str = "live") -> ZoneRawResponse:
        return ZoneRawResponse.model_validate(self._request("GET", f"/api/v1/zones/{zone}/raw", params={"view": view}))

    def list_records(
        self,
        *,
        zone: Optional[str] = None,
        record_type: Optional[str] = None,
        search: Optional[str] = None,
        include_draft: bool = True,
    ) -> RecordListResponse:
        params: Dict[str, Any] = {"include_draft": "true" if include_draft else "false"}
        if zone:
            params["zone"] = zone
        if record_type:
            params["type"] = record_type.upper()
        if search:
            params["search"] = search
        return RecordListResponse.model_validate(self._request("GET", "/api/v1/records", params=params))

    def create_record(
        self,
        *,
        name: str,
        value: str,
        record_type: str = "A",
        zone: str = "lps.ufrj.br",
        ttl: Optional[str] = None,
        priority: Optional[int] = None,
        comment: Optional[str] = None,
        section: Optional[str] = None,
        sync_ptr: bool = True,
        cname_aliases: Optional[List[str]] = None,
        auto_commit: bool = False,
        commit_message: Optional[str] = None,
        author: str = "api",
    ) -> RecordMutationResponse:
        payload: Dict[str, Any] = {
            "zone": zone,
            "name": name,
            "type": record_type.upper(),
            "value": value,
            "sync_ptr": sync_ptr,
            "cname_aliases": cname_aliases or [],
            "auto_commit": auto_commit,
            "author": author,
        }
        if ttl is not None:
            payload["ttl"] = ttl
        if priority is not None:
            payload["priority"] = priority
        if comment is not None:
            payload["comment"] = comment
        if section is not None:
            payload["section"] = section
        if commit_message is not None:
            payload["commit_message"] = commit_message
        return RecordMutationResponse.model_validate(self._request("POST", "/api/v1/records", json_body=payload))

    def update_record(
        self,
        record_id: str,
        *,
        name: Optional[str] = None,
        value: Optional[str] = None,
        ttl: Optional[str] = None,
        priority: Optional[int] = None,
        comment: Optional[str] = None,
        sync_ptr: bool = True,
        auto_commit: bool = False,
        commit_message: Optional[str] = None,
        author: str = "api",
    ) -> RecordMutationResponse:
        payload: Dict[str, Any] = {"sync_ptr": sync_ptr, "auto_commit": auto_commit, "author": author}
        if name is not None:
            payload["name"] = name
        if value is not None:
            payload["value"] = value
        if ttl is not None:
            payload["ttl"] = ttl
        if priority is not None:
            payload["priority"] = priority
        if comment is not None:
            payload["comment"] = comment
        if commit_message is not None:
            payload["commit_message"] = commit_message
        return RecordMutationResponse.model_validate(
            self._request("PATCH", f"/api/v1/records/{record_id}", json_body=payload)
        )

    def delete_record(
        self,
        record_id: str,
        *,
        sync_ptr: bool = True,
        auto_commit: bool = False,
        commit_message: Optional[str] = None,
        author: str = "api",
    ) -> RecordMutationResponse:
        params: Dict[str, Any] = {
            "sync_ptr": "true" if sync_ptr else "false",
            "auto_commit": "true" if auto_commit else "false",
            "author": author,
        }
        if commit_message:
            params["commit_message"] = commit_message
        return RecordMutationResponse.model_validate(
            self._request("DELETE", f"/api/v1/records/{record_id}", params=params)
        )

    def list_subnets(self, *, include_draft: bool = True) -> SubnetListResponse:
        return SubnetListResponse.model_validate(
            self._request("GET", "/api/v1/subnets", params={"include_draft": "true" if include_draft else "false"})
        )

    def get_subnet_ipam(self, cidr: str, *, include_draft: bool = True) -> SubnetIpamResponse:
        return SubnetIpamResponse.model_validate(
            self._request(
                "GET",
                f"/api/v1/subnets/{cidr}",
                params={"include_draft": "true" if include_draft else "false"},
            )
        )

    def get_changes(self) -> PendingChangesResponse:
        return PendingChangesResponse.model_validate(self._request("GET", "/api/v1/changes"))

    def validate_changes(self) -> ValidateResponse:
        return ValidateResponse.model_validate(self._request("POST", "/api/v1/changes/validate"))

    def commit_changes(self, message: str, *, author: str = "admin") -> CommitResponse:
        return CommitResponse.model_validate(
            self._request("POST", "/api/v1/changes/commit", json_body={"message": message, "author": author})
        )

    def discard_changes(self) -> DiscardResponse:
        return DiscardResponse.model_validate(self._request("DELETE", "/api/v1/changes"))

    def list_revisions(self) -> RevisionListResponse:
        return RevisionListResponse.model_validate(self._request("GET", "/api/v1/revisions"))

    def get_revision(self, rev_id: str) -> RevisionDetailResponse:
        return RevisionDetailResponse.model_validate(self._request("GET", f"/api/v1/revisions/{rev_id}"))

    def rollback_revision(self, rev_id: str, *, author: str = "admin") -> CommitResponse:
        return CommitResponse.model_validate(
            self._request("POST", f"/api/v1/revisions/{rev_id}/rollback", params={"author": author})
        )

    def audit(self, *, include_draft: bool = False) -> AuditResponse:
        return AuditResponse.model_validate(
            self._request("GET", "/api/v1/audit", params={"include_draft": "true" if include_draft else "false"})
        )

    def lookup(self, query: str, *, record_type: str = "A") -> LookupResponse:
        return LookupResponse.model_validate(
            self._request("GET", "/api/v1/lookup", params={"q": query, "type": record_type.upper()})
        )
