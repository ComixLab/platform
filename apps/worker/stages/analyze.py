"""Real comixlab.media.analyze stage handler backed by MediaAnalysisPort."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
from pathlib import Path

from packages.core.domain import (
    CandidateFrame,
    MediaAnalysisDocument,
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


def _compute_cache_key(video_path: Path, analyzer_id: str, max_frames: int) -> str:
    """Compute a deterministic SHA-256 cache key for video bytes and analysis settings."""
    hasher = hashlib.sha256()
    with video_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    hasher.update(analyzer_id.encode("utf-8"))
    hasher.update(str(max_frames).encode("utf-8"))
    return hasher.hexdigest()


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
    workspace_id = message.workspace_id
    project_id = message.project_id
    job_id = message.job_id

    working_copy_key = str(message.payload.get("working_copy_key", "")).strip()
    if not is_tenant_working_key(workspace_id, project_id, job_id, working_copy_key):
        raise PermanentStageError("Invalid or unauthorized working_copy_key")

    prefix = working_prefix(workspace_id, project_id, job_id)
    analysis_key = f"{workspace_id}/{project_id}/analysis/{job_id}/analysis.v1.json"

    with tempfile.TemporaryDirectory(prefix="cxl_analyze_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        video_path = tmp_root / Path(working_copy_key).name
        frames_dir = tmp_root / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        analysis_path = tmp_root / "analysis.v1.json"

        storage.download_file(
            bucket=working_bucket,
            object_key=working_copy_key,
            dest_path=video_path,
        )
        result = analyzer.analyze(video_path, frames_dir, max_frames=max_frames)
        cache_key = _compute_cache_key(video_path, result.analyzer_id, max_frames)

        candidate_frames: list[CandidateFrame] = []
        for frame in result.frames:
            frame_key = f"{prefix}/frames/{frame.local_filename}"
            frame_path = frames_dir / frame.local_filename
            storage.upload_file(
                bucket=working_bucket,
                object_key=frame_key,
                src_path=frame_path,
                content_type="image/jpeg",
            )
            candidate_frames.append(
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

        doc = MediaAnalysisDocument(
            schema_version="1.0",
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            working_copy_key=working_copy_key,
            cache_key=cache_key,
            analyzer_id=result.analyzer_id,
            duration_ms=result.duration_ms,
            shots=result.shots,
            frames=tuple(candidate_frames),
        )
        analysis_path.write_text(
            json.dumps(dataclasses.asdict(doc), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        storage.upload_file(
            bucket=story_bucket,
            object_key=analysis_key,
            src_path=analysis_path,
            content_type="application/json",
        )

    face_count = sum(len(frame.faces) for frame in candidate_frames)
    return MediaAnalysisStageResult(
        working_copy_key=working_copy_key,
        analysis_key=analysis_key,
        cache_key=cache_key,
        analyzer_id=result.analyzer_id,
        shot_count=len(result.shots),
        frame_count=len(candidate_frames),
        face_count=face_count,
        duration_ms=result.duration_ms,
    )
