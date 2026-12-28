"""Payload parsing for Stage 10 export requests (formats, target, export id)."""

from __future__ import annotations

from typing import cast

from apps.worker.stages.common import payload_str
from packages.core.domain import (
    EXPORT_ID_PATTERN,
    VALID_EXPORT_FORMATS,
    VALID_EXPORT_TARGETS,
    ExportFormat,
    ExportTarget,
    StageMessage,
    StageName,
    new_export_id,
)
from packages.core.errors import PermanentStageError


def is_on_demand_export(message: StageMessage) -> bool:
    """True for API-requested exports (carry an ``export_id``); the pipeline's own do not."""
    return message.stage == StageName.EXPORT and bool(payload_str(message, "export_id"))


def resolve_formats(
    message: StageMessage, default_formats: tuple[ExportFormat, ...]
) -> tuple[ExportFormat, ...]:
    raw = message.payload.get("formats")
    if raw is None:
        return default_formats
    if not isinstance(raw, list) or not raw:
        raise PermanentStageError("Payload 'formats' must be a non-empty list")
    parsed: list[ExportFormat] = []
    for item in raw:
        if not isinstance(item, str) or item not in VALID_EXPORT_FORMATS:
            raise PermanentStageError(f"Unsupported export format: {item!r}")
        parsed.append(cast(ExportFormat, item))
    return tuple(dict.fromkeys(parsed))


def resolve_target(message: StageMessage, default_target: ExportTarget) -> ExportTarget:
    raw = payload_str(message, "target")
    if not raw:
        return default_target
    if raw not in VALID_EXPORT_TARGETS:
        raise PermanentStageError(f"Unsupported export target: {raw!r}")
    return cast(ExportTarget, raw)


def resolve_export_id(message: StageMessage) -> str:
    """On-demand requests carry an API-minted ``export_id``; pipeline exports mint their own."""
    raw = payload_str(message, "export_id")
    if not raw:
        return new_export_id()
    if not EXPORT_ID_PATTERN.fullmatch(raw):
        raise PermanentStageError(f"Invalid export_id: {raw!r}")
    return raw
