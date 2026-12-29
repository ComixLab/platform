"""Structured worker log events (no secrets, tokens, or raw user content)."""

from __future__ import annotations

import logging
import os
import traceback

from packages.adapters.observability import current_trace_fields, emit_json
from packages.core.domain import StageMessage
from packages.core.errors import PermanentStageError

logger = logging.getLogger("comixlab.worker")


MAX_ERROR_MESSAGE_CHARS = 300


def permanent_error_message(exc: BaseException) -> str:
    """Return a bounded, single-line message for a deliberate permanent failure.

    Only call this for exceptions the worker raises itself (``PermanentStageError``): their text
    names keys and reasons, never user media, transcripts or secrets.
    """
    text = " ".join(str(exc).split())
    return text[:MAX_ERROR_MESSAGE_CHARS]


def exception_location(exc: BaseException) -> str | None:
    """Return ``file:line in function`` of the frame that raised ``exc`` (no message, no locals).

    Safe for any exception: messages can embed user text or SQL parameters, a code location cannot.
    """
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return None
    last = frames[-1]
    return f"{os.path.basename(last.filename)}:{last.lineno} in {last.name}"


def failure_fields(exc: Exception) -> dict[str, object]:
    """Safe, bounded fields describing a stage failure for its log line."""
    fields: dict[str, object] = {
        "error_code": type(exc).__name__,
        "error_location": exception_location(exc),
    }
    if isinstance(exc, PermanentStageError):
        fields["error_message"] = permanent_error_message(exc)
    return fields


def log_event(
    message: StageMessage, event: str, *, level: int = logging.INFO, **extra: object
) -> None:
    """Emit one JSON log line scoped to the message's workspace, project, job, and stage."""
    fields: dict[str, object] = {
        "workspace_id": message.workspace_id,
        "project_id": message.project_id,
        "job_id": message.job_id,
        "stage": message.stage.value,
        **current_trace_fields(),
        **extra,
    }
    emit_json(logger, level, event, **fields)


def trace_carrier(message: StageMessage) -> dict[str, str] | None:
    raw = message.payload.get("_trace")
    if not isinstance(raw, dict):
        return None
    return {str(k): str(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
