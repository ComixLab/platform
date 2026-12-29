"""One JSON log schema for every service (API structlog events and worker stdlib lines).

Every line carries ``event``, ``level`` (lowercase), ``timestamp`` (UTC ISO-8601) and ``service``,
plus the caller's correlation fields (``request_id``, ``workspace_id``, ``project_id``, ``job_id``,
``stage``, ``trace_id``, ``span_id``). Callers must pass only safe values: never secrets, tokens,
presigned URLs or raw user content.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

_service_name = ""


def set_service_name(name: str) -> None:
    """Record the service name stamped on every log line (set once by configure_logging)."""
    global _service_name
    _service_name = name


def service_name() -> str:
    return _service_name


def emit_json(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Log one JSON line at ``level``; ``None`` fields are dropped, unknown types become ``str``."""
    record: dict[str, Any] = {
        "event": event,
        "level": logging.getLevelName(level).lower(),
        "timestamp": datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z"),
    }
    if _service_name:
        record["service"] = _service_name
    record.update({key: value for key, value in fields.items() if value is not None})
    logger.log(level, json.dumps(record, default=str))
