from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Request

from ..schemas import (
    CommitRequest,
    CommitResponse,
    DiscardResponse,
    ErrorResponse,
    PendingChangesResponse,
    ValidateResponse,
)
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1/changes",
    tags=["Changes (Staging & Commit)"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


@router.get("", response_model=PendingChangesResponse, summary="Inspect pending staged changes and unified zone diffs")
def get_changes(request: Request) -> PendingChangesResponse:
    return _svc(request).get_pending_changes()


@router.post("/validate", response_model=ValidateResponse, summary="Dry-run named-checkzone validation against current draft")
def validate_draft(request: Request) -> ValidateResponse:
    return _svc(request).validate_draft()


@router.post("/commit", response_model=CommitResponse, summary="Atomically commit draft, bump SOA serials, snapshot, and reload BIND9")
def commit_draft(request: Request, payload: CommitRequest) -> CommitResponse:
    return _svc(request).commit_draft(payload, client_ip=_client_ip(request))


@router.delete("", response_model=DiscardResponse, summary="Discard all pending draft changes")
def discard_draft(request: Request) -> DiscardResponse:
    return _svc(request).discard_draft(client_ip=_client_ip(request))
