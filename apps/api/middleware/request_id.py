from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

import structlog
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

REQUEST_ID_HEADER = "X-Request-Id"
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
logger = structlog.get_logger("comixlab.http")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Binds a correlation request ID to logs and echoes X-Request-Id on responses."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "").strip()
        # Never trust arbitrary client input in logs/headers: accept only a bounded safe charset.
        valid = _REQUEST_ID_PATTERN.fullmatch(incoming) is not None
        request_id = incoming if valid else f"req_{uuid4().hex[:16]}"
        start = time.perf_counter()

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info("http_request_completed", status_code=status_code, duration_ms=duration_ms)
            structlog.contextvars.clear_contextvars()

        response.headers[REQUEST_ID_HEADER] = request_id
        return response
