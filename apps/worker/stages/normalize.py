"""Real comixlab.media.normalize stage handler backed by FFmpeg."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from packages.core.domain import StageMessage, is_tenant_source_key, working_prefix
from packages.core.errors import PermanentStageError
from packages.core.ports import MediaProcessorPort, StoragePort


@dataclass(frozen=True)
class NormalizationResult:
    """Normalized working-copy artifacts stored in cxl-working-media-<env>."""

    source_object_key: str
    working_copy_key: str
    audio_track_key: str
    normalized_fps: int
    video_bytes: int
    audio_bytes: int


def run_normalize_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    media: MediaProcessorPort,
    source_bucket: str,
    working_bucket: str,
    target_fps: int = 30,
) -> NormalizationResult:
    """Normalize source video and audio track and upload artifacts to working storage."""
    source_key = str(message.payload.get("object_key", "")).strip()
    if not is_tenant_source_key(message.workspace_id, message.project_id, source_key):
        raise PermanentStageError("Invalid or unauthorized object_key")

    prefix = working_prefix(message.workspace_id, message.project_id, message.job_id)
    working_copy_key = f"{prefix}/video_normalized.mp4"
    audio_track_key = f"{prefix}/audio_16k.wav"

    with tempfile.TemporaryDirectory(prefix="cxl_norm_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        src_path = tmp_root / Path(source_key).name
        video_out = tmp_root / "video_normalized.mp4"
        audio_out = tmp_root / "audio_16k.wav"

        storage.download_file(bucket=source_bucket, object_key=source_key, dest_path=src_path)
        output = media.normalize(src_path, video_out, audio_out, target_fps=target_fps)
        storage.upload_file(
            bucket=working_bucket,
            object_key=working_copy_key,
            src_path=video_out,
            content_type="video/mp4",
        )
        storage.upload_file(
            bucket=working_bucket,
            object_key=audio_track_key,
            src_path=audio_out,
            content_type="audio/wav",
        )

    return NormalizationResult(
        source_object_key=source_key,
        working_copy_key=working_copy_key,
        audio_track_key=audio_track_key,
        normalized_fps=output.normalized_fps,
        video_bytes=output.video_bytes,
        audio_bytes=output.audio_bytes,
    )
