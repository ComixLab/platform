"""Probe and normalize value objects for Stages 1-2."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MediaProbe:
    """Technical metadata extracted from a media file via ffprobe."""

    format_name: str
    video_codec: str | None
    width: int
    height: int
    duration_ms: int
    fps: float
    has_audio: bool
    rotation_deg: int = 0


@dataclass(frozen=True)
class MediaNormalizeOutput:
    """Byte sizes and frame rate produced by media normalization."""

    video_bytes: int
    audio_bytes: int
    normalized_fps: int
