from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..schemas import ErrorResponse, ZoneListResponse, ZoneRawResponse
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1/zones",
    tags=["Zones"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


@router.get("", response_model=ZoneListResponse, summary="List managed BIND9 zones")
def list_zones(request: Request) -> ZoneListResponse:
    return _svc(request).list_zones()


@router.get("/{zone}/raw", response_model=ZoneRawResponse, summary="Get raw BIND9 zone file content")
def get_zone_raw(
    request: Request,
    zone: str,
    view: str = Query("live", pattern="^(live|draft)$", description="Inspect `live` or `draft` rendered zone file."),
) -> ZoneRawResponse:
    return _svc(request).get_zone_raw(zone, view=view)
