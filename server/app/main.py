from __future__ import annotations

import inspect
import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .backend import DnsBackend, SystemBindBackend
from .config import Settings
from .exceptions import DomainServiceError
from .routers import changes, health, records, revisions, subnets, tools, zones
from .schemas import ErrorResponse
from .service import DomainService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app(
    *,
    settings: Optional[Settings] = None,
    backend: Optional[DnsBackend] = None,
    service: Optional[DomainService] = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    svc = service or DomainService(backend=backend or SystemBindBackend(cfg), settings=cfg)

    docs_url = "/docs" if cfg.enable_docs else None
    redoc_url = "/redoc" if cfg.enable_docs else None
    openapi_url = "/openapi.json" if cfg.enable_docs else None

    app_kwargs: Dict[str, Any] = {
        "title": "LPS Domain REST API",
        "version": "1.0.0",
        "description": (
            "Headless transactional BIND9 DNS & IPAM control plane for ns.lps.ufrj.br "
            "(Stage -> Diff -> Validate -> Commit & Rollback)."
        ),
        "docs_url": docs_url,
        "redoc_url": redoc_url,
        "openapi_url": openapi_url,
    }
    # Guard against FastAPI 0.165+ native telemetry / opentelemetry-api incompatibility
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        app_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}

    application = FastAPI(**app_kwargs)
    application.state.settings = cfg
    application.state.service = svc

    @application.exception_handler(DomainServiceError)
    async def handle_domain_error(_request: Request, exc: DomainServiceError) -> JSONResponse:
        body = ErrorResponse(error_code=exc.error_code, detail=exc.detail)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump(mode="json"))

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        body = ErrorResponse(error_code="VALIDATION_ERROR", detail=str(exc.errors()))
        return JSONResponse(status_code=422, content=body.model_dump(mode="json"))

    application.include_router(health.router)
    application.include_router(zones.router)
    application.include_router(records.router)
    application.include_router(subnets.router)
    application.include_router(changes.router)
    application.include_router(revisions.router)
    application.include_router(tools.router)

    return application


app = create_app()
