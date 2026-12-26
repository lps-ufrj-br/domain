from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..schemas import AuditResponse, ErrorResponse, LookupResponse
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1",
    tags=["Audit & Diagnostics"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


@router.get("/audit", response_model=AuditResponse, summary="Run named-checkconf, named-checkzone, and A<->PTR consistency audit")
def audit(
    request: Request,
    include_draft: bool = Query(False, description="Audit draft zones instead of live production zones."),
) -> AuditResponse:
    return _svc(request).audit(include_draft=include_draft)


@router.get("/lookup", response_model=LookupResponse, summary="Run live dig lookup against local BIND9 (127.0.0.1)")
def lookup(
    request: Request,
    q: str = Query(..., min_length=1, max_length=253, description="Hostname, FQDN, or IPv4 address."),
    type: str = Query("A", description="DNS record type (A, CNAME, PTR, MX, TXT, NS)."),
) -> LookupResponse:
    return _svc(request).lookup(q, type)
