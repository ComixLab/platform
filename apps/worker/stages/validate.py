"""Stubbed comixlab.media.validate stage handler."""

from __future__ import annotations

from dataclasses import dataclass

from packages.core.domain import StageMessage


@dataclass(frozen=True)
class ValidationResult:
    """Validated source media inspection output."""

    object_key: str
    real_mime_type: str
    duration_ms: int
    has_audio: bool
    is_valid: bool


def run_validate_stage(message: StageMessage) -> ValidationResult:
    """Inspect source media headers, codecs, rotation, and duration.

    Production implementation invokes ffprobe (LGPL build verified in docs/LICENSES.md)
    and rejects spoofed or corrupt uploads before normalization.
    """
    object_key = str(message.payload.get("object_key", "")).strip()
    if not object_key:
        raise ValueError("object_key is required for comixlab.media.validate")

    return ValidationResult(
        object_key=object_key,
        real_mime_type="video/mp4",
        duration_ms=600_000,
        has_audio=True,
        is_valid=True,
    )
