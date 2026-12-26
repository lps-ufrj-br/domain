from __future__ import annotations

from fastapi import APIRouter, Request

from ..schemas import HealthResponse
from ..service import DomainService

router = APIRouter(tags=["Health"])


def _svc(request: Request) -> DomainService:
    return request.app.state.service


@router.get("/health", response_model=HealthResponse, summary="Check BIND9 and DNS zones readiness")
def health(request: Request) -> HealthResponse:
    return _svc(request).health()
