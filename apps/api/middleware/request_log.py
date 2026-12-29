"""The single per-request log line: correlation ids and a level that keeps polling quiet."""

from __future__ import annotations

import structlog
from fastapi import Request

logger = structlog.get_logger("comixlab.http")

HTTP_ERROR_STATUS = 400
HTTP_SERVER_ERROR_STATUS = 500
HTTP_CONFLICT_STATUS = 409
# Probes and client polling hit these every few seconds; successful calls would drown real events.
QUIET_ROUTES = frozenset(
    {"/healthz", "/readyz", "/v1/jobs/{job_id}", "/v1/jobs/{job_id}/exports/{export_id}"}
)
# "Not ready yet" is the normal answer while an export renders, so it is not a client error.
_EXPECTED_WHILE_POLLING = frozenset({HTTP_CONFLICT_STATUS})


def request_log_level(method: str, route: str | None, status_code: int) -> str:
    """Pick the level: 5xx error, other failures warning, healthy polling debug, else info."""
    if status_code >= HTTP_SERVER_ERROR_STATUS:
        return "error"
    polling = method == "GET" and route in QUIET_ROUTES
    if polling and (status_code < HTTP_ERROR_STATUS or status_code in _EXPECTED_WHILE_POLLING):
        return "debug"
    return "warning" if status_code >= HTTP_ERROR_STATUS else "info"


def log_request(request: Request, *, status_code: int, duration_ms: float) -> None:
    """Emit ``http_request_completed`` with tenant/job ids known by the time the route has run."""
    route = getattr(request.scope.get("route"), "path", None)
    params = request.scope.get("path_params") or {}
    level = request_log_level(request.method, route, status_code)
    fields = {
        "route": route,
        "workspace_id": getattr(request.state, "workspace_id", None),
        "project_id": params.get("project_id"),
        "job_id": params.get("job_id"),
    }
    getattr(logger, level)(
        "http_request_completed",
        status_code=status_code,
        duration_ms=duration_ms,
        **{key: value for key, value in fields.items() if value is not None},
    )
