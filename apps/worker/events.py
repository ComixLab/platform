"""Structured worker log events (no secrets, tokens, or raw user content)."""

from __future__ import annotations

import json
import logging

from packages.adapters.observability import current_trace_fields
from packages.core.domain import StageMessage

logger = logging.getLogger("comixlab.worker")


MAX_ERROR_MESSAGE_CHARS = 300


def permanent_error_message(exc: BaseException) -> str:
    """Return a bounded, single-line message for a deliberate permanent failure.

    Only call this for exceptions the worker raises itself (``PermanentStageError``): their text
    names keys and reasons, never user media, transcripts or secrets.
    """
    text = " ".join(str(exc).split())
    return text[:MAX_ERROR_MESSAGE_CHARS]


def log_event(message: StageMessage, event: str, **extra: object) -> None:
    """Emit one JSON log line scoped to the message's workspace, project, job, and stage."""
    record: dict[str, object] = {
        "event": event,
        "workspace_id": message.workspace_id,
        "project_id": message.project_id,
        "job_id": message.job_id,
        "stage": message.stage.value,
        **current_trace_fields(),
        **extra,
    }
    logger.info(json.dumps(record))


def trace_carrier(message: StageMessage) -> dict[str, str] | None:
    raw = message.payload.get("_trace")
    if not isinstance(raw, dict):
        return None
    return {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
