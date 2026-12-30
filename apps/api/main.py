"""FastAPI application factory for ComixLab Platform API."""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from apps.api.config import Settings
from apps.api.dependencies import Container, build_container
from apps.api.middleware.cf_access import CloudflareAccessMiddleware
from apps.api.middleware.request_id import REQUEST_ID_HEADER, RequestContextMiddleware
from apps.api.openapi import API_DESCRIPTION, API_TITLE, API_VERSION, TAGS_METADATA
from apps.api.routers import (
    exports_router,
    health_router,
    jobs_router,
    page_plan_router,
    projects_router,
    publication_router,
    speakers_router,
    story_router,
    stylized_panels_router,
    uploads_router,
)
from packages.adapters.observability import (
    configure_logging,
    configure_otel,
    configure_sentry,
    tag_sentry_request,
)
from packages.core.errors import AuthenticationError, PersistenceError

if TYPE_CHECKING:  # newer FastAPI only; the runtime must not depend on the module
    from fastapi.telemetry import TelemetryConfig

logger = structlog.get_logger("comixlab.api")

# FastAPI's built-in telemetry exports exception messages, tracebacks and query strings. Tracing
# comes from FastAPIInstrumentor instead, so keep every built-in signal off.
_NATIVE_TELEMETRY_OFF: TelemetryConfig = {
    "tracing": False,
    "metrics": False,
    "logs": False,
    "operation_spans": False,
    "auto_configure": False,
}


def _configure_observability(cfg: Settings) -> bool:
    """Set up logging, Sentry and OTel; return whether OTel instrumentation is enabled."""
    configure_logging(
        level=cfg.obs_log_level,
        json_logs=cfg.obs_log_json,
        service=cfg.obs_service_name,
    )
    configure_sentry(
        dsn=cfg.obs_sentry_dsn.get_secret_value(),
        environment=cfg.env,
    )
    return configure_otel(
        service_name=cfg.obs_service_name,
        environment=cfg.env,
        otlp_endpoint=cfg.obs_otel_otlp_endpoint,
        otlp_headers=cfg.obs_otel_otlp_headers.get_secret_value(),
    )


def _build_fastapi(cfg: Settings) -> FastAPI:
    docs = cfg.docs_enabled
    return FastAPI(
        telemetry=_NATIVE_TELEMETRY_OFF,
        title=API_TITLE,
        version=API_VERSION,
        description=API_DESCRIPTION,
        openapi_tags=TAGS_METADATA,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
        generate_unique_id_function=lambda route: route.name,
        swagger_ui_parameters={"persistAuthorization": True, "displayRequestDuration": True},
    )


def _add_middleware(application: FastAPI, cfg: Settings) -> None:
    application.add_middleware(CloudflareAccessMiddleware, settings=cfg)
    origins = [o.strip() for o in cfg.api_cors_origins.split(",") if o.strip()]
    if origins:
        # Outside auth, so preflights are answered before it runs.
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-Id"],
            expose_headers=["X-Request-Id"],
            max_age=3600,
        )
    # Added last so it is outermost: every response, including CORS preflights and rejections,
    # gets exactly one request log line and an X-Request-Id.
    application.add_middleware(RequestContextMiddleware)


def _register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(AuthenticationError)
    async def _authentication_error(_: Request, exc: AuthenticationError) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={"detail": str(exc)},
            headers={"WWW-Authenticate": "Bearer"},
        )

    @application.exception_handler(PersistenceError)
    async def _persistence_error(_: Request, exc: PersistenceError) -> JSONResponse:
        # Message may embed SQL parameters (user text); log the type only.
        logger.error("persistence_error", error_type=type(exc).__name__)
        return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})

    @application.exception_handler(Exception)
    async def _unhandled_error(request: Request, _: Exception) -> PlainTextResponse:
        # Sent from outside RequestContextMiddleware, which never sees this response; Starlette
        # still re-raises, so the error is logged and reported as before.
        request_id = getattr(request.state, "request_id", None)
        headers = {REQUEST_ID_HEADER: request_id} if request_id else None
        return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)


def create_app(container: Container | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_container = container or build_container(Settings())
    cfg = app_container.settings
    otel_enabled = _configure_observability(cfg)
    application = _build_fastapi(cfg)
    application.state.container = app_container
    _add_middleware(application, cfg)
    if otel_enabled:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(application, server_request_hook=tag_sentry_request)
    _register_exception_handlers(application)
    for router in (
        health_router,
        projects_router,
        uploads_router,
        jobs_router,
        speakers_router,
        story_router,
        page_plan_router,
        stylized_panels_router,
        publication_router,
        exports_router,
    ):
        application.include_router(router)
    return application


app = create_app()
