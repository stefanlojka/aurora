"""FastAPI application factory."""

from __future__ import annotations

import logging
import re
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.exc import OperationalError

from app.api.routers import admin, auth, documents, integration, models, review, system
from app.core import metrics
from app.core.config import get_settings
from app.core.db import is_unreachable
from app.core.errors import AuroraError, DatabaseUnavailable
from app.core.logging import configure_logging, request_id_var

log = logging.getLogger("aurora.api")

API_PREFIX = "/api/v1"
# A request id goes into the logs and the audit trail, so a client can't write just anything there.
REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
# The documentation page runs scripts from another website, at the same address as the app. `sandbox`
# gives it an origin of its own, so it can't read the app's sign-in token, and it may contact nobody.
DOCS_POLICY = (
    "sandbox allow-scripts; default-src 'none'; script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; img-src data:; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'")
# Anybody can send any method, and each new label value is a new time series for good.
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}


def _error_headers(exc: AuroraError) -> dict[str, str] | None:
    if exc.status_code == 401:
        return {"WWW-Authenticate": "Bearer"}
    retry_after = exc.details.get("retry_after_seconds")
    if exc.status_code in {429, 503} and isinstance(retry_after, int):
        return {"Retry-After": str(retry_after)}
    return None


def create_app() -> FastAPI:
    settings = get_settings()  # fails fast on invalid configuration
    settings.check_sign_in()  # the API signs and checks tokens: refuse to start without a secret
    settings.check_language_model()
    configure_logging(settings.service_name, settings.log_level)

    expose_docs = settings.profile != "production"
    app = FastAPI(
        title="AURORA API",
        version="1.0.0",
        description=(
            "Enterprise AI document processing: ingestion, OCR, classification, extraction, "
            "validation, human review and an integration API for approved results."
        ),
        openapi_url=f"{API_PREFIX}/openapi.json" if expose_docs else None,
        docs_url=None,  # below
        redoc_url=None,
    )

    if expose_docs:
        @app.get(f"{API_PREFIX}/docs", include_in_schema=False)
        def docs() -> HTMLResponse:
            page = get_swagger_ui_html(
                openapi_url="", title=app.title, swagger_favicon_url="data:,",
                swagger_ui_parameters={"spec": app.openapi(), "supportedSubmitMethods": []})
            page.headers["Content-Security-Policy"] = DOCS_POLICY
            return page

    @app.middleware("http")
    async def observe(request: Request, call_next):
        rid = request.headers.get("X-Request-ID", "")
        if not REQUEST_ID.fullmatch(rid):
            rid = uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = 500
        try:
            try:
                response = await call_next(request)
            except Exception as exc:
                # Answered here: outside of this function, the request id is gone.
                response = await unhandled(request, exc)
            status = response.status_code
            response.headers["X-Request-ID"] = rid
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault("X-Frame-Options", "DENY")
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            route_path = getattr(route, "path", "unmatched")
            method = request.method if request.method in METHODS else "OTHER"
            metrics.HTTP_REQUESTS.labels(method, route_path, str(status)).inc()
            metrics.HTTP_LATENCY.labels(method, route_path).observe(elapsed)
            if route_path not in {"/metrics", "/health/live", "/health/ready"}:
                log.info(
                    "request",
                    extra={
                        "method": method,
                        "route": route_path,
                        "status": status,
                        "duration_ms": round(elapsed * 1000, 1),
                        "principal_id": getattr(request.state, "principal_id", None),
                    },
                )
            request_id_var.reset(token)

    # Added last, so that it is outside of `observe` and its headers are on every answer.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @app.exception_handler(AuroraError)
    async def aurora_error(_request: Request, exc: AuroraError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.code,
                "message": exc.message,
                "details": exc.details,
                "request_id": request_id_var.get(),
            },
            headers=_error_headers(exc),
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": "request_validation_failed",
                "message": "The request is invalid",
                "details": {"errors": errors},
                "request_id": request_id_var.get(),
            },
        )

    @app.exception_handler(OperationalError)
    async def database_error(request: Request, exc: OperationalError) -> JSONResponse:
        if not is_unreachable(exc):
            return await unhandled(request, exc)
        log.error("database unreachable", exc_info=exc)
        return await aurora_error(
            request, DatabaseUnavailable("The database is temporarily unavailable"))

    async def unhandled(_request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled error", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_error",
                "message": "An internal error occurred",
                "details": {},
                "request_id": request_id_var.get(),
            },
        )

    app.include_router(system.router)
    for router in (auth.router, documents.router, review.router, integration.router,
                   models.router, admin.router):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
