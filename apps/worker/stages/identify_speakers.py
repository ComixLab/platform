"""Stage 5 (comixlab.ai.identify-speakers) handler backed by SpeakerDiarizationPort."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from apps.worker.stages.artifact_parsing import parse_analysis, parse_transcript
from apps.worker.stages.common import payload_str, upload_json_document
from packages.core.domain import (
    SpeakerDiarizationResult,
    SpeakerDocument,
    StageMessage,
    is_tenant_job_artifact_key,
)
from packages.core.errors import PermanentStageError
from packages.core.ports import SpeakerDiarizationPort, StoragePort


@dataclasses.dataclass(frozen=True)
class IdentifySpeakersStageResult:
    """Metadata summary of a persisted speakers.v1.json artifact."""

    speakers_key: str
    cache_key: str
    diarizer_id: str
    speaker_count: int
    turn_count: int


def _compute_cache_key(
    transcript_bytes: bytes,
    analysis_bytes: bytes,
    diarizer_id: str,
) -> str:
    """Compute a deterministic SHA-256 cache key over inputs and diarizer version."""
    hasher = hashlib.sha256()
    hasher.update(transcript_bytes)
    hasher.update(b"\x00")
    hasher.update(analysis_bytes)
    hasher.update(b"\x00")
    hasher.update(diarizer_id.encode("utf-8"))
    return hasher.hexdigest()


def _require_artifact_key(message: StageMessage, field: str, category: str) -> str:
    key = payload_str(message, field)
    if not is_tenant_job_artifact_key(
        message.workspace_id, message.project_id, message.job_id, category, key
    ):
        raise PermanentStageError(f"Invalid or unauthorized {field}")
    return key


def _download_json(
    storage: StoragePort, bucket: str, object_key: str, dest: Path
) -> tuple[bytes, dict[str, Any]]:
    storage.download_file(bucket=bucket, object_key=object_key, dest_path=dest)
    raw_bytes = dest.read_bytes()
    try:
        return raw_bytes, json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PermanentStageError(f"Invalid JSON input artifact: {exc}") from exc


def _new_speakers_key(message: StageMessage) -> str:
    """Per-attempt immutable key so concurrent Stage 5 deliveries never clobber each other."""
    return (
        f"{message.workspace_id}/{message.project_id}/speakers/"
        f"{message.job_id}/speakers.{uuid4().hex[:12]}.v1.json"
    )


def _summarize(
    speakers_key: str, cache_key: str, result: SpeakerDiarizationResult
) -> IdentifySpeakersStageResult:
    return IdentifySpeakersStageResult(
        speakers_key=speakers_key,
        cache_key=cache_key,
        diarizer_id=result.diarizer_id,
        speaker_count=len(result.speakers),
        turn_count=len(result.turns),
    )


def _build_document(
    message: StageMessage,
    transcript_key: str,
    analysis_key: str,
    cache_key: str,
    result: SpeakerDiarizationResult,
) -> SpeakerDocument:
    return SpeakerDocument(
        schema_version="1.0",
        job_id=message.job_id,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        transcript_key=transcript_key,
        analysis_key=analysis_key,
        cache_key=cache_key,
        diarizer_id=result.diarizer_id,
        status="awaiting_confirmation",
        speakers=result.speakers,
        turns=result.turns,
        characters=(),
        mappings=(),
        confirmed_at=None,
    )


def run_identify_speakers_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    diarizer: SpeakerDiarizationPort,
    story_bucket: str,
    character_notes: str | None = None,
) -> IdentifySpeakersStageResult:
    """Group transcript segments into speaker clusters and persist speakers.v1.json."""
    transcript_key = _require_artifact_key(message, "transcript_key", "transcripts")
    analysis_key = _require_artifact_key(message, "analysis_key", "analysis")
    speakers_key = _new_speakers_key(message)

    with tempfile.TemporaryDirectory(prefix="cxl_speakers_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        transcript_bytes, transcript_raw = _download_json(
            storage, story_bucket, transcript_key, tmp_root / "transcript.v1.json"
        )
        analysis_bytes, analysis_raw = _download_json(
            storage, story_bucket, analysis_key, tmp_root / "analysis.v1.json"
        )
        result = diarizer.diarize(
            transcript=parse_transcript(transcript_raw),
            analysis=parse_analysis(analysis_raw),
            character_notes=character_notes,
        )
        cache_key = _compute_cache_key(transcript_bytes, analysis_bytes, result.diarizer_id)
        document = _build_document(message, transcript_key, analysis_key, cache_key, result)
        upload_json_document(
            storage,
            bucket=story_bucket,
            object_key=speakers_key,
            document=document,
            work_dir=tmp_root,
        )

    return _summarize(speakers_key, cache_key, result)
