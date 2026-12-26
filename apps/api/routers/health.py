"""Liveness and readiness probes."""

from __future__ import annotations

from fastapi import APIRouter

from apps.api.routers.deps import ContainerDep

health_router = APIRouter(tags=["health"])


@health_router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@health_router.get("/readyz")
def readyz(container: ContainerDep) -> dict[str, str]:
    """Readiness probe reporting active environment."""
    return {"status": "ready", "env": container.settings.env}
