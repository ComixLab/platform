"""FastAPI application factory for ComixLab Platform API."""

from __future__ import annotations

from fastapi import FastAPI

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


def create_app(container: Container | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_container = container or build_container(Settings())
    cfg = app_container.settings
    configure_logging(level=cfg.obs_log_level, json_logs=cfg.obs_log_json)
    configure_sentry(
        dsn=cfg.obs_sentry_dsn,
        environment=cfg.env,
        traces_sample_rate=cfg.obs_sentry_traces_sample_rate,
    )
    otel_enabled = configure_otel(
        service_name=cfg.obs_service_name,
        environment=cfg.env,
        otlp_endpoint=cfg.obs_otel_otlp_endpoint,
        otlp_headers=cfg.obs_otel_otlp_headers,
    )
    application = FastAPI(title="ComixLab Platform API", version="0.1.0")
    application.state.container = app_container
    application.add_middleware(CloudflareAccessMiddleware, settings=app_container.settings)
    application.add_middleware(RequestContextMiddleware)
    if otel_enabled:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(application)
    application.include_router(health_router)
    application.include_router(projects_router)
    application.include_router(jobs_router)
    return application


app = create_app()
