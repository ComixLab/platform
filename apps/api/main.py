"""FastAPI application factory for ComixLab Platform API."""

from __future__ import annotations

from fastapi import FastAPI

from apps.api.config import Settings
from apps.api.dependencies import Container, build_container
from apps.api.middleware.cf_access import CloudflareAccessMiddleware
from apps.api.routers import health_router, jobs_router, projects_router


def create_app(container: Container | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app_container = container or build_container(Settings())
    application = FastAPI(title="ComixLab Platform API", version="0.1.0")
    application.state.container = app_container
    application.add_middleware(CloudflareAccessMiddleware, settings=app_container.settings)
    application.include_router(health_router)
    application.include_router(projects_router)
    application.include_router(jobs_router)
    return application


app = create_app()
