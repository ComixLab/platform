"""FastAPI application factory for ComixLab Platform API."""

from __future__ import annotations

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from apps.api.config import Settings
from apps.api.dependencies import Container, build_container
from apps.api.middleware.cf_access import CloudflareAccessMiddleware
from apps.api.middleware.request_id import RequestContextMiddleware
from apps.api.routers import health_router, jobs_router, projects_router
from packages.adapters.observability import (
    configure_logging,
    configure_otel,
    configure_sentry,
)
from packages.core.errors import AuthenticationError, PersistenceError

logger = structlog.get_logger("comixlab.api")


def create_app(container: Container | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_container = container or build_container(Settings())
    cfg = app_container.settings
    configure_logging(level=cfg.obs_log_level, json_logs=cfg.obs_log_json)
    configure_sentry(
        dsn=cfg.obs_sentry_dsn.get_secret_value(),
        environment=cfg.env,
        traces_sample_rate=cfg.obs_sentry_traces_sample_rate,
    )
    otel_enabled = configure_otel(
        service_name=cfg.obs_service_name,
        environment=cfg.env,
        otlp_endpoint=cfg.obs_otel_otlp_endpoint,
        otlp_headers=cfg.obs_otel_otlp_headers.get_secret_value(),
    )
    application = FastAPI(title="ComixLab Platform API", version="0.1.0")
    application.state.container = app_container
    application.add_middleware(CloudflareAccessMiddleware, settings=app_container.settings)
    application.add_middleware(RequestContextMiddleware)
    origins = [o.strip() for o in app_container.settings.api_cors_origins.split(",") if o.strip()]
    if origins:
        # Added last so it is outermost: preflights are answered before auth runs.
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-Id"],
            expose_headers=["X-Request-Id"],
            max_age=3600,
        )
    if otel_enabled:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(application)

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

    application.include_router(health_router)
    application.include_router(projects_router)
    application.include_router(jobs_router)
    return application


app = create_app()
