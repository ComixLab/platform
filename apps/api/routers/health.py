"""Liveness and readiness probes."""

from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException

from apps.api.routers.deps import ContainerDep

health_router = APIRouter(tags=["health"])
logger = structlog.get_logger("comixlab.health")


@health_router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@health_router.get("/readyz")
def readyz(container: ContainerDep) -> dict[str, str]:
    """Readiness probe verifying database connectivity when configured."""
    if container.db_ping is not None:
        try:
            container.db_ping()
        except Exception as exc:
            logger.warning("readiness_db_check_failed", error=type(exc).__name__)
            raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ready", "env": container.settings.env}
