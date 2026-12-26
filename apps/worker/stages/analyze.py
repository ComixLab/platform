"""Real comixlab.media.analyze stage handler backed by MediaAnalysisPort."""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path

from apps.worker.stages.common import payload_str, sha256_digest, upload_json_document
from packages.core.domain import (
    CandidateFrame,
    ExtractedFrame,
    MediaAnalysisDocument,
    MediaAnalysisResult,
    StageMessage,
    is_tenant_working_key,
    working_prefix,
)
from packages.core.errors import PermanentStageError
from packages.core.ports import MediaAnalysisPort, StoragePort


@dataclasses.dataclass(frozen=True)
class MediaAnalysisStageResult:
    """Metadata summary of a persisted analysis.v1.json artifact."""

    working_copy_key: str
    analysis_key: str
    cache_key: str
    analyzer_id: str
    shot_count: int
    frame_count: int
    face_count: int
    duration_ms: int


def _upload_candidate_frames(
    storage: StoragePort,
    *,
    bucket: str,
    prefix: str,
    frames_dir: Path,
    frames: tuple[ExtractedFrame, ...],
) -> tuple[CandidateFrame, ...]:
    """Upload extracted JPEGs to working storage and map them to durable CandidateFrames."""
    candidates: list[CandidateFrame] = []
    for frame in frames:
        frame_key = f"{prefix}/frames/{frame.local_filename}"
        storage.upload_file(
            bucket=bucket,
            object_key=frame_key,
            src_path=frames_dir / frame.local_filename,
            content_type="image/jpeg",
        )
        candidates.append(
            CandidateFrame(
                frame_id=frame.frame_id,
                timestamp_ms=frame.timestamp_ms,
                shot_id=frame.shot_id,
                object_key=frame_key,
                sharpness_score=frame.sharpness_score,
                width=frame.width,
                height=frame.height,
                faces=frame.faces,
                has_text_overlay=frame.has_text_overlay,
            )
        )
    return tuple(candidates)


def _require_working_key(message: StageMessage) -> str:
    key = payload_str(message, "working_copy_key")
    if not is_tenant_working_key(message.workspace_id, message.project_id, message.job_id, key):
        raise PermanentStageError("Invalid or unauthorized working_copy_key")
    return key


def _analysis_key(message: StageMessage) -> str:
    return f"{message.workspace_id}/{message.project_id}/analysis/{message.job_id}/analysis.v1.json"


def _summarize(
    working_copy_key: str,
    analysis_key: str,
    cache_key: str,
    result: MediaAnalysisResult,
    frames: tuple[CandidateFrame, ...],
) -> MediaAnalysisStageResult:
    return MediaAnalysisStageResult(
        working_copy_key=working_copy_key,
        analysis_key=analysis_key,
        cache_key=cache_key,
        analyzer_id=result.analyzer_id,
        shot_count=len(result.shots),
        frame_count=len(frames),
        face_count=sum(len(frame.faces) for frame in frames),
        duration_ms=result.duration_ms,
    )


def _build_document(
    message: StageMessage,
    working_copy_key: str,
    cache_key: str,
    result: MediaAnalysisResult,
    frames: tuple[CandidateFrame, ...],
) -> MediaAnalysisDocument:
    return MediaAnalysisDocument(
        schema_version="1.0",
        job_id=message.job_id,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        working_copy_key=working_copy_key,
        cache_key=cache_key,
        analyzer_id=result.analyzer_id,
        duration_ms=result.duration_ms,
        shots=result.shots,
        frames=frames,
    )


def run_analyze_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    analyzer: MediaAnalysisPort,
    working_bucket: str,
    story_bucket: str,
    max_frames: int = 120,
) -> MediaAnalysisStageResult:
    """Analyze a normalized video, upload candidate frames, and persist analysis.v1.json."""
    working_copy_key = _require_working_key(message)
    analysis_key = _analysis_key(message)

    with tempfile.TemporaryDirectory(prefix="cxl_analyze_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        video_path = tmp_root / Path(working_copy_key).name
        frames_dir = tmp_root / "frames"
        frames_dir.mkdir()
        storage.download_file(
            bucket=working_bucket, object_key=working_copy_key, dest_path=video_path
        )
        result = analyzer.analyze(video_path, frames_dir, max_frames=max_frames)
        cache_key = sha256_digest(video_path, result.analyzer_id, str(max_frames))
        frames = _upload_candidate_frames(
            storage,
            bucket=working_bucket,
            prefix=working_prefix(message.workspace_id, message.project_id, message.job_id),
            frames_dir=frames_dir,
            frames=result.frames,
        )
        document = _build_document(message, working_copy_key, cache_key, result, frames)
        upload_json_document(
            storage,
            bucket=story_bucket,
            object_key=analysis_key,
            document=document,
            work_dir=tmp_root,
        )

    return _summarize(working_copy_key, analysis_key, cache_key, result, frames)
