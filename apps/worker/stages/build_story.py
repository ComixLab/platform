"""Stage 6 (`comixlab.ai.build-story`): assemble format-neutral StoryDocument v1.0."""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from apps.worker.stages.artifact_parsing import parse_analysis, parse_speakers, parse_transcript
from apps.worker.stages.common import payload_str, upload_json_document
from packages.core.domain import (
    MediaAnalysisDocument,
    SpeakerDocument,
    StageMessage,
    StorySignals,
    StoryTimeRange,
    TranscriptDocument,
    is_tenant_job_artifact_key,
    story_document_to_dict,
)
from packages.core.errors import PermanentStageError, StorageObjectNotFoundError
from packages.core.ports import StoragePort, StoryBuilderPort


@dataclass(frozen=True)
class BuildStoryResult:
    """Summary returned after persisting an immutable StoryDocument v1.0 artifact."""

    story_key: str
    cache_key: str
    builder_id: str
    scene_count: int
    beat_count: int
    character_count: int


def _require_artifact_key(message: StageMessage, field: str, category: str) -> str:
    key = payload_str(message, field)
    if not key or not is_tenant_job_artifact_key(
        message.workspace_id, message.project_id, message.job_id, category, key
    ):
        raise PermanentStageError(f"Invalid or missing {field}: {key!r}")
    return key


def _download_json(storage: StoragePort, *, bucket: str, key: str, dest: Path) -> dict[str, Any]:
    try:
        storage.download_file(bucket=bucket, object_key=key, dest_path=dest)
    except (StorageObjectNotFoundError, FileNotFoundError) as exc:
        raise PermanentStageError(f"Missing upstream artifact: {key}") from exc
    try:
        parsed = json.loads(dest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PermanentStageError(f"Corrupt JSON artifact {key}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise PermanentStageError(f"Expected JSON object in artifact {key}")
    return parsed


def _parse_time_ranges(items: Any, field: str) -> tuple[StoryTimeRange, ...]:
    if not isinstance(items, list):
        raise PermanentStageError(f"signals.{field} must be a list")
    ranges: list[StoryTimeRange] = []
    for item in items:
        if not isinstance(item, dict):
            raise PermanentStageError(f"signals.{field} entries must be objects")
        start_ms, end_ms = int(item["start_ms"]), int(item["end_ms"])
        if start_ms < 0 or end_ms < start_ms:
            raise PermanentStageError(f"Invalid time range in signals.{field}")
        note_raw = item.get("note")
        note = str(note_raw) if note_raw is not None else None
        ranges.append(StoryTimeRange(start_ms=start_ms, end_ms=end_ms, note=note))
    return tuple(ranges)


def _parse_signals(raw: Any) -> StorySignals:
    if raw is None:
        return StorySignals()
    if not isinstance(raw, dict):
        raise PermanentStageError("signals payload must be an object")
    try:
        return StorySignals(
            must_include=_parse_time_ranges(raw.get("must_include", []), "must_include"),
            must_exclude=_parse_time_ranges(raw.get("must_exclude", []), "must_exclude"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Malformed signals payload: {exc}") from exc


def _compute_cache_key(paths: tuple[Path, ...], signals_raw: Any) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_bytes())
    digest.update(json.dumps(signals_raw or {}, sort_keys=True).encode("utf-8"))
    digest.update(b"story:v1")
    return digest.hexdigest()


def _load_inputs(
    message: StageMessage,
    *,
    storage: StoragePort,
    story_bucket: str,
    work_dir: Path,
) -> tuple[TranscriptDocument, MediaAnalysisDocument, SpeakerDocument, tuple[Path, ...]]:
    keys = (
        _require_artifact_key(message, "transcript_key", "transcripts"),
        _require_artifact_key(message, "analysis_key", "analysis"),
        _require_artifact_key(message, "speakers_key", "speakers"),
    )
    paths = (work_dir / "transcript.json", work_dir / "analysis.json", work_dir / "speakers.json")
    t_raw = _download_json(storage, bucket=story_bucket, key=keys[0], dest=paths[0])
    a_raw = _download_json(storage, bucket=story_bucket, key=keys[1], dest=paths[1])
    s_raw = _download_json(storage, bucket=story_bucket, key=keys[2], dest=paths[2])
    speakers = parse_speakers(s_raw)
    if speakers.status != "confirmed":
        raise PermanentStageError(
            f"Speakers must be confirmed before building story (status={speakers.status!r})"
        )
    return parse_transcript(t_raw), parse_analysis(a_raw), speakers, paths


def run_build_story_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    story_builder: StoryBuilderPort,
    story_bucket: str,
) -> BuildStoryResult:
    """Download transcript, analysis, and confirmed speakers, then emit story.<token>.v1.json."""
    signals_raw = message.payload.get("signals")
    signals = _parse_signals(signals_raw)
    ws, prj, job = message.workspace_id, message.project_id, message.job_id
    story_key = f"{ws}/{prj}/stories/{job}/story.{uuid4().hex[:12]}.v1.json"
    with tempfile.TemporaryDirectory(prefix="cxl_story_") as tmp_dir:
        work_dir = Path(tmp_dir)
        transcript, analysis, speakers, paths = _load_inputs(
            message, storage=storage, story_bucket=story_bucket, work_dir=work_dir
        )
        cache_key = _compute_cache_key(paths, signals_raw)
        built = story_builder.build(
            source_id=job, transcript=transcript, analysis=analysis,
            speakers=speakers, signals=signals,
        )
        upload_json_document(
            storage,
            bucket=story_bucket,
            object_key=story_key,
            document=story_document_to_dict(built.document),
            work_dir=work_dir,
        )
    return BuildStoryResult(
        story_key=story_key,
        cache_key=cache_key,
        builder_id=built.builder_id,
        scene_count=len(built.document.scenes),
        beat_count=sum(len(scene.beats) for scene in built.document.scenes),
        character_count=len(built.document.characters),
    )
