from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, status

from ..schemas import (
    ErrorResponse,
    RecordCreateRequest,
    RecordListResponse,
    RecordMutationResponse,
    RecordType,
    RecordUpdateRequest,
)
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1/records",
    tags=["Records"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


@router.get("", response_model=RecordListResponse, summary="List DNS records across managed zones")
def list_records(
    request: Request,
    zone: Optional[str] = Query(None, description="Filter by zone name (e.g. lps.ufrj.br)."),
    type: Optional[RecordType] = Query(None, description="Filter by DNS record type."),
    search: Optional[str] = Query(None, description="Substring filter on name, value, or comment."),
    include_draft: bool = Query(True, description="Include staged draft changes in returned records."),
) -> RecordListResponse:
    return _svc(request).list_records(
        zone=zone,
        record_type=type,
        search=search,
        include_draft=include_draft,
    )


@router.post(
    "",
    response_model=RecordMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create DNS record in staging draft (or commit immediately with auto_commit=true)",
)
def create_record(request: Request, payload: RecordCreateRequest) -> RecordMutationResponse:
    return _svc(request).create_record(payload, client_ip=_client_ip(request))


@router.patch(
    "/{record_id}",
    response_model=RecordMutationResponse,
    summary="Update existing DNS record (stages change and optionally syncs PTR)",
)
def update_record(request: Request, record_id: str, payload: RecordUpdateRequest) -> RecordMutationResponse:
    return _svc(request).update_record(record_id, payload, client_ip=_client_ip(request))


@router.delete(
    "/{record_id}",
    response_model=RecordMutationResponse,
    summary="Delete DNS record (stages change and optionally removes matching PTR)",
)
def delete_record(
    request: Request,
    record_id: str,
    sync_ptr: bool = Query(True, description="Also remove matching reverse PTR record."),
    auto_commit: bool = Query(False, description="Immediately validate, commit, and reload BIND9."),
    commit_message: Optional[str] = Query(None, description="Commit message when auto_commit=true."),
    author: str = Query("api", description="Actor name recorded in revision metadata."),
) -> RecordMutationResponse:
    return _svc(request).delete_record(
        record_id,
        sync_ptr=sync_ptr,
        auto_commit=auto_commit,
        commit_message=commit_message,
        author=author,
        client_ip=_client_ip(request),
    )
