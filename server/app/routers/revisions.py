from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request

from ..schemas import CommitResponse, ErrorResponse, RevisionDetailResponse, RevisionListResponse
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1/revisions",
    tags=["Revisions & Rollback"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


@router.get("", response_model=RevisionListResponse, summary="List historical DNS commit revisions")
def list_revisions(request: Request) -> RevisionListResponse:
    return _svc(request).list_revisions()


@router.get("/{rev_id}", response_model=RevisionDetailResponse, summary="Get revision metadata and unified diffs")
def get_revision(request: Request, rev_id: str) -> RevisionDetailResponse:
    return _svc(request).get_revision(rev_id)


@router.post("/{rev_id}/rollback", response_model=CommitResponse, summary="Rollback zones to state before a revision and reload BIND9")
def rollback_revision(
    request: Request,
    rev_id: str,
    author: str = Query("admin", description="Actor performing the rollback."),
) -> CommitResponse:
    return _svc(request).rollback_revision(rev_id, author=author, client_ip=_client_ip(request))
