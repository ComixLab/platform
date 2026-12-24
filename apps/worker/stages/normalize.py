"""Stubbed comixlab.media.normalize stage handler."""

from __future__ import annotations

from dataclasses import dataclass

from packages.core.domain import StageMessage


@dataclass(frozen=True)
class NormalizationResult:
    """Normalized working-copy artifacts stored in cxl-working-media-<env>."""

    source_object_key: str
    working_copy_key: str
    audio_track_key: str
    normalized_fps: int


def run_normalize_stage(message: StageMessage) -> NormalizationResult:
    """Normalize VFR video, mobile rotation, and audio into a standard working copy."""
    source_key = str(message.payload.get("object_key", "")).strip()
    if not source_key:
        raise ValueError("object_key is required for comixlab.media.normalize")

    prefix = f"{message.workspace_id}/{message.project_id}/working/{message.job_id}"
    return NormalizationResult(
        source_object_key=source_key,
        working_copy_key=f"{prefix}/video_normalized.mp4",
        audio_track_key=f"{prefix}/audio_16k.wav",
        normalized_fps=30,
    )
