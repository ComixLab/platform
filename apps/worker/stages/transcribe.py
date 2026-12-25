"""Real comixlab.ai.transcribe stage handler backed by TranscriptionPort."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
from pathlib import Path

from packages.core.domain import StageMessage, TranscriptDocument, is_tenant_working_key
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


def _compute_cache_key(audio_path: Path, model_name: str, language: str | None) -> str:
    """Compute a deterministic SHA-256 cache key for audio bytes and ASR settings."""
    hasher = hashlib.sha256()
    with audio_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    hasher.update(model_name.encode("utf-8"))
    hasher.update((language or "auto").encode("utf-8"))
    return hasher.hexdigest()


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
    audio_track_key = str(message.payload.get("audio_track_key", "")).strip()
    if not is_tenant_working_key(
        message.workspace_id,
        message.project_id,
        message.job_id,
        audio_track_key,
    ):
        raise PermanentStageError("Invalid or unauthorized audio_track_key")

    transcript_key = (
        f"{message.workspace_id}/{message.project_id}/transcripts/"
        f"{message.job_id}/transcript.v1.json"
    )

    with tempfile.TemporaryDirectory(prefix="cxl_asr_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        audio_path = tmp_root / Path(audio_track_key).name
        transcript_path = tmp_root / "transcript.v1.json"

        storage.download_file(
            bucket=working_bucket,
            object_key=audio_track_key,
            dest_path=audio_path,
        )
        result = transcriber.transcribe(audio_path, language=language or None)
        cache_key = _compute_cache_key(audio_path, result.model_name, language)

        doc = TranscriptDocument(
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
        transcript_path.write_text(
            json.dumps(dataclasses.asdict(doc), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        storage.upload_file(
            bucket=story_bucket,
            object_key=transcript_key,
            src_path=transcript_path,
            content_type="application/json",
        )

    word_count = sum(len(segment.text.split()) for segment in result.segments)
    return TranscriptionStageResult(
        audio_track_key=audio_track_key,
        transcript_key=transcript_key,
        cache_key=cache_key,
        language=result.language,
        segment_count=len(result.segments),
        word_count=word_count,
        duration_ms=result.duration_ms,
    )
