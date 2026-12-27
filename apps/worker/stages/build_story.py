"""Stage 6 (`comixlab.ai.build-story`): assemble format-neutral StoryDocument v1.0."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from apps.worker.stages.artifact_parsing import parse_analysis, parse_speakers, parse_transcript
from apps.worker.stages.common import (
    download_json_object,
    require_artifact_key,
    sha256_files,
    upload_json_document,
)
from packages.core.domain import (
    MediaAnalysisDocument,
    SpeakerDocument,
    StageMessage,
    StorySignals,
    StoryTimeRange,
    TranscriptDocument,
    story_document_to_dict,
)
from packages.core.errors import PermanentStageError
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
    return sha256_files(paths, json.dumps(signals_raw or {}, sort_keys=True), "story:v1")


def _load_inputs(
    message: StageMessage,
    *,
    storage: StoragePort,
    story_bucket: str,
    work_dir: Path,
) -> tuple[TranscriptDocument, MediaAnalysisDocument, SpeakerDocument, tuple[Path, ...]]:
    keys = (
        require_artifact_key(message, "transcript_key", "transcripts"),
        require_artifact_key(message, "analysis_key", "analysis"),
        require_artifact_key(message, "speakers_key", "speakers"),
    )
    paths = (work_dir / "transcript.json", work_dir / "analysis.json", work_dir / "speakers.json")
    t_raw = download_json_object(storage, bucket=story_bucket, key=keys[0], dest=paths[0])
    a_raw = download_json_object(storage, bucket=story_bucket, key=keys[1], dest=paths[1])
    s_raw = download_json_object(storage, bucket=story_bucket, key=keys[2], dest=paths[2])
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
            source_id=job,
            transcript=transcript,
            analysis=analysis,
            speakers=speakers,
            signals=signals,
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
