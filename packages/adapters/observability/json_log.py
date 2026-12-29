"""One JSON log schema for every service, emitted through the shared structlog pipeline.

Every line carries ``event``, ``level`` (lowercase), ``timestamp`` (UTC ISO-8601) and ``service``,
plus the caller's correlation fields (``request_id``, ``workspace_id``, ``project_id``, ``job_id``,
``stage``, ``trace_id``, ``span_id``). Callers must pass only safe values: never secrets, tokens,
presigned URLs or raw user content (``redaction`` is only a safety net).
"""

from __future__ import annotations

import logging
from typing import Any

import structlog

_service_name = ""


def set_service_name(name: str) -> None:
    """Record the service name stamped on every log line (set once by configure_logging)."""
    global _service_name
    _service_name = name


def service_name() -> str:
    return _service_name


def emit_json(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Log one event under ``logger``'s name at ``level``; ``None`` fields are dropped."""
    present = {key: value for key, value in fields.items() if value is not None}
    structlog.get_logger(logger.name).log(level, event, **present)
