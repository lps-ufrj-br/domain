from __future__ import annotations

import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import Depends, Header, Request

from .config import Settings
from .exceptions import BindUnavailableError, UnauthorizedError

audit_logger = logging.getLogger("lps.domain_api.audit")


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def require_api_key(
    request: Request,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
    settings: Settings = Depends(get_settings),
) -> str:
    expected = settings.api_key
    if not expected:
        raise BindUnavailableError(
            "DOMAIN_API_KEY is not configured on the server (fail-closed).",
            error_code="API_KEY_NOT_CONFIGURED",
        )

    provided = (x_api_key or "").strip()
    if not provided and authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided = parts[1].strip()

    if not provided or not hmac.compare_digest(provided, expected):
        raise UnauthorizedError("Invalid or missing API key (provide X-API-Key or Authorization: Bearer <token>).")

    return provided


def emit_audit_log(
    action: str,
    *,
    zone: Optional[str] = None,
    author: Optional[str] = None,
    client_ip: Optional[str] = None,
    status: str = "ok",
    details: Optional[Dict[str, Any]] = None,
) -> None:
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "zone": zone,
        "author": author,
        "client_ip": client_ip,
        "status": status,
        "details": details or {},
    }
    audit_logger.info(json.dumps(record, ensure_ascii=False))
