"""Real comixlab.ai.transcribe stage handler backed by TranscriptionPort."""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path

from apps.worker.stages.common import payload_str, sha256_digest, upload_json_document
from packages.core.domain import (
    StageMessage,
    TranscriptDocument,
    TranscriptResult,
    is_tenant_working_key,
)
from packages.core.errors import PermanentStageError
from packages.core.ports import StoragePort, TranscriptionPort


@dataclasses.dataclass(frozen=True)
class TranscriptionStageResult:
    """Metadata summary of a persisted transcript.v1.json artifact."""

    audio_track_key: str
    transcript_key: str
    cache_key: str
    language: str
    segment_count: int
    word_count: int
    duration_ms: int


def _require_audio_key(message: StageMessage) -> str:
    audio_track_key = payload_str(message, "audio_track_key")
    if not is_tenant_working_key(
        message.workspace_id, message.project_id, message.job_id, audio_track_key
    ):
        raise PermanentStageError("Invalid or unauthorized audio_track_key")
    return audio_track_key


def _transcript_key(message: StageMessage) -> str:
    return (
        f"{message.workspace_id}/{message.project_id}/transcripts/"
        f"{message.job_id}/transcript.v1.json"
    )


def _build_document(
    message: StageMessage, audio_track_key: str, result: TranscriptResult
) -> TranscriptDocument:
    return TranscriptDocument(
        schema_version="1.0",
        job_id=message.job_id,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        audio_key=audio_track_key,
        language=result.language,
        language_probability=result.language_probability,
        duration_ms=result.duration_ms,
        model_name=result.model_name,
        segments=result.segments,
    )


def run_transcribe_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    transcriber: TranscriptionPort,
    working_bucket: str,
    story_bucket: str,
    language: str | None = None,
) -> TranscriptionStageResult:
    """Transcribe normalized 16 kHz audio and upload transcript.v1.json to story storage."""
    audio_track_key = _require_audio_key(message)
    transcript_key = _transcript_key(message)

    with tempfile.TemporaryDirectory(prefix="cxl_asr_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        audio_path = tmp_root / Path(audio_track_key).name
        storage.download_file(
            bucket=working_bucket, object_key=audio_track_key, dest_path=audio_path
        )
        result = transcriber.transcribe(audio_path, language=language or None)
        cache_key = sha256_digest(audio_path, result.model_name, language or "auto")
        upload_json_document(
            storage,
            bucket=story_bucket,
            object_key=transcript_key,
            document=_build_document(message, audio_track_key, result),
            work_dir=tmp_root,
        )

    return TranscriptionStageResult(
        audio_track_key=audio_track_key,
        transcript_key=transcript_key,
        cache_key=cache_key,
        language=result.language,
        segment_count=len(result.segments),
        word_count=sum(len(segment.text.split()) for segment in result.segments),
        duration_ms=result.duration_ms,
    )
