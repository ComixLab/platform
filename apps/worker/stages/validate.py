"""Real comixlab.media.validate stage handler backed by ffprobe."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from apps.worker.stages.common import payload_str, sha256_digest
from packages.core.domain import MediaProbe, StageMessage, is_tenant_source_key
from packages.core.errors import MediaInputError, PermanentStageError
from packages.core.ports import MediaProcessorPort, StoragePort

ALLOWED_FORMATS = frozenset({"mov", "mp4", "matroska", "webm"})
ALLOWED_VIDEO_CODECS = frozenset({"h264", "hevc", "vp9", "av1"})


@dataclass(frozen=True)
class ValidationResult:
    """Validated source media inspection output."""

    object_key: str
    cache_key: str
    format_name: str
    video_codec: str
    width: int
    height: int
    duration_ms: int
    has_audio: bool
    is_valid: bool


def _validate_probe(
    probe: MediaProbe,
    *,
    min_duration_ms: int,
    max_duration_ms: int,
    max_dimension: int,
) -> str:
    """Validate container format, video codec, duration, and dimensions."""
    formats = {item.strip().lower() for item in probe.format_name.split(",") if item.strip()}
    if not (formats & ALLOWED_FORMATS):
        raise PermanentStageError(f"Unsupported container format: {probe.format_name}")

    video_codec = (probe.video_codec or "").strip().lower()
    if not video_codec or video_codec not in ALLOWED_VIDEO_CODECS:
        raise PermanentStageError(f"Unsupported or missing video codec: {probe.video_codec}")

    if probe.duration_ms < min_duration_ms or probe.duration_ms > max_duration_ms:
        raise PermanentStageError(
            f"Duration {probe.duration_ms}ms outside allowed range "
            f"[{min_duration_ms}ms, {max_duration_ms}ms]"
        )

    if not (0 < probe.width <= max_dimension) or not (0 < probe.height <= max_dimension):
        raise PermanentStageError(
            f"Dimensions {probe.width}x{probe.height} exceed limit {max_dimension}px"
        )

    return video_codec


def _probe_or_fail(media: MediaProcessorPort, src_path: Path) -> MediaProbe:
    try:
        return media.probe(src_path)
    except MediaInputError as exc:
        # ffprobe rejected the file itself: retrying cannot help.
        raise PermanentStageError("Source media is unreadable or corrupt") from exc


def run_validate_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    media: MediaProcessorPort,
    source_bucket: str,
    min_duration_ms: int = 1_000,
    max_duration_ms: int = 1_800_000,
    max_dimension: int = 4096,
) -> ValidationResult:
    """Download, hash, probe, and validate source media against guardrails."""
    object_key = payload_str(message, "object_key")
    if not is_tenant_source_key(message.workspace_id, message.project_id, object_key):
        raise PermanentStageError("Invalid or unauthorized object_key")

    with tempfile.TemporaryDirectory(prefix="cxl_val_") as tmp_dir:
        src_path = Path(tmp_dir) / Path(object_key).name
        storage.download_file(bucket=source_bucket, object_key=object_key, dest_path=src_path)
        cache_key = sha256_digest(src_path)
        probe = _probe_or_fail(media, src_path)

    video_codec = _validate_probe(
        probe,
        min_duration_ms=min_duration_ms,
        max_duration_ms=max_duration_ms,
        max_dimension=max_dimension,
    )
    return ValidationResult(
        object_key=object_key,
        cache_key=cache_key,
        format_name=probe.format_name,
        video_codec=video_codec,
        width=probe.width,
        height=probe.height,
        duration_ms=probe.duration_ms,
        has_audio=probe.has_audio,
        is_valid=True,
    )
