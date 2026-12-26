from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..schemas import ErrorResponse, SubnetIpamResponse, SubnetListResponse
from ..security import require_api_key
from ..service import DomainService

router = APIRouter(
    prefix="/api/v1/subnets",
    tags=["IPAM"],
    dependencies=[Depends(require_api_key)],
    responses={401: {"model": ErrorResponse}},
)


def _svc(request: Request) -> DomainService:
    return request.app.state.service


@router.get("", response_model=SubnetListResponse, summary="List managed /24 IPAM subnets")
def list_subnets(
    request: Request,
    include_draft: bool = Query(True, description="Include staged draft changes in subnet occupancy."),
) -> SubnetListResponse:
    return _svc(request).list_subnets(include_draft=include_draft)


@router.get("/{cidr:path}", response_model=SubnetIpamResponse, summary="Get 256-slot (16x16) IPAM map for a /24 subnet")
def get_subnet_ipam(
    request: Request,
    cidr: str,
    include_draft: bool = Query(True, description="Include staged draft changes."),
) -> SubnetIpamResponse:
    return _svc(request).get_subnet_ipam(cidr, include_draft=include_draft)
