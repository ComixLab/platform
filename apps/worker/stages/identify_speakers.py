"""Stage 5 (comixlab.ai.identify-speakers) handler backed by SpeakerDiarizationPort."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from packages.core.domain import (
    CandidateFrame,
    FaceBox,
    MediaAnalysisDocument,
    ShotBoundary,
    SpeakerDocument,
    StageMessage,
    TranscriptDocument,
    TranscriptSegment,
    TranscriptWord,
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


def _parse_word(raw_word: dict[str, Any]) -> TranscriptWord:
    return TranscriptWord(
        word=str(raw_word["word"]),
        start_ms=int(raw_word["start_ms"]),
        end_ms=int(raw_word["end_ms"]),
        probability=float(raw_word["probability"]),
    )


def _parse_segment(seg: dict[str, Any]) -> TranscriptSegment:
    return TranscriptSegment(
        id=int(seg["id"]),
        start_ms=int(seg["start_ms"]),
        end_ms=int(seg["end_ms"]),
        text=str(seg["text"]),
        words=tuple(_parse_word(w) for w in seg.get("words", [])),
        avg_logprob=float(seg["avg_logprob"]) if seg.get("avg_logprob") is not None else None,
        no_speech_prob=(
            float(seg["no_speech_prob"]) if seg.get("no_speech_prob") is not None else None
        ),
    )


def _parse_transcript(raw: dict[str, Any]) -> TranscriptDocument:
    """Deserialize transcript.v1.json into a TranscriptDocument domain record."""
    try:
        return TranscriptDocument(
            schema_version=str(raw["schema_version"]),
            job_id=str(raw["job_id"]),
            workspace_id=str(raw["workspace_id"]),
            project_id=str(raw["project_id"]),
            audio_key=str(raw["audio_key"]),
            language=str(raw["language"]),
            language_probability=float(raw["language_probability"]),
            duration_ms=int(raw["duration_ms"]),
            model_name=str(raw["model_name"]),
            segments=tuple(_parse_segment(seg) for seg in raw["segments"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Malformed transcript document: {exc}") from exc


def _parse_shot(raw_shot: dict[str, Any]) -> ShotBoundary:
    return ShotBoundary(
        shot_id=str(raw_shot["shot_id"]),
        start_ms=int(raw_shot["start_ms"]),
        end_ms=int(raw_shot["end_ms"]),
        candidate_frame_ids=tuple(str(fid) for fid in raw_shot.get("candidate_frame_ids", [])),
    )


def _parse_face(raw_box: dict[str, Any]) -> FaceBox:
    return FaceBox(
        x=float(raw_box["x"]),
        y=float(raw_box["y"]),
        w=float(raw_box["w"]),
        h=float(raw_box["h"]),
        confidence=float(raw_box["confidence"]),
    )


def _parse_frame(raw_frame: dict[str, Any]) -> CandidateFrame:
    return CandidateFrame(
        frame_id=str(raw_frame["frame_id"]),
        timestamp_ms=int(raw_frame["timestamp_ms"]),
        shot_id=str(raw_frame["shot_id"]),
        object_key=str(raw_frame["object_key"]),
        sharpness_score=float(raw_frame["sharpness_score"]),
        width=int(raw_frame["width"]),
        height=int(raw_frame["height"]),
        faces=tuple(_parse_face(b) for b in raw_frame.get("faces", [])),
        has_text_overlay=raw_frame.get("has_text_overlay"),
    )


def _parse_analysis(raw: dict[str, Any]) -> MediaAnalysisDocument:
    """Deserialize analysis.v1.json into a MediaAnalysisDocument domain record."""
    try:
        return MediaAnalysisDocument(
            schema_version=str(raw["schema_version"]),
            job_id=str(raw["job_id"]),
            workspace_id=str(raw["workspace_id"]),
            project_id=str(raw["project_id"]),
            working_copy_key=str(raw["working_copy_key"]),
            cache_key=str(raw["cache_key"]),
            analyzer_id=str(raw["analyzer_id"]),
            duration_ms=int(raw["duration_ms"]),
            shots=tuple(_parse_shot(s) for s in raw["shots"]),
            frames=tuple(_parse_frame(f) for f in raw["frames"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Malformed analysis document: {exc}") from exc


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


def run_identify_speakers_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    diarizer: SpeakerDiarizationPort,
    story_bucket: str,
    character_notes: str | None = None,
) -> IdentifySpeakersStageResult:
    """Group transcript segments into speaker clusters and persist speakers.v1.json."""
    transcript_key = str(message.payload.get("transcript_key", "")).strip()
    if not is_tenant_job_artifact_key(
        message.workspace_id,
        message.project_id,
        message.job_id,
        "transcripts",
        transcript_key,
    ):
        raise PermanentStageError("Invalid or unauthorized transcript_key")

    analysis_key = str(message.payload.get("analysis_key", "")).strip()
    if not is_tenant_job_artifact_key(
        message.workspace_id,
        message.project_id,
        message.job_id,
        "analysis",
        analysis_key,
    ):
        raise PermanentStageError("Invalid or unauthorized analysis_key")

    # Per-attempt immutable key prevents concurrent Stage 5 deliveries from clobbering each other.
    speakers_key = (
        f"{message.workspace_id}/{message.project_id}/speakers/"
        f"{message.job_id}/speakers.{uuid4().hex[:12]}.v1.json"
    )

    with tempfile.TemporaryDirectory(prefix="cxl_speakers_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        transcript_path = tmp_root / "transcript.v1.json"
        analysis_path = tmp_root / "analysis.v1.json"
        speakers_path = tmp_root / "speakers.v1.json"

        storage.download_file(
            bucket=story_bucket,
            object_key=transcript_key,
            dest_path=transcript_path,
        )
        storage.download_file(
            bucket=story_bucket,
            object_key=analysis_key,
            dest_path=analysis_path,
        )
        transcript_bytes = transcript_path.read_bytes()
        analysis_bytes = analysis_path.read_bytes()
        try:
            transcript_raw = json.loads(transcript_bytes.decode("utf-8"))
            analysis_raw = json.loads(analysis_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PermanentStageError(f"Invalid JSON input artifact: {exc}") from exc

        transcript_doc = _parse_transcript(transcript_raw)
        analysis_doc = _parse_analysis(analysis_raw)

        result = diarizer.diarize(
            transcript=transcript_doc,
            analysis=analysis_doc,
            character_notes=character_notes,
        )
        cache_key = _compute_cache_key(transcript_bytes, analysis_bytes, result.diarizer_id)

        doc = SpeakerDocument(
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
        speakers_path.write_text(
            json.dumps(dataclasses.asdict(doc), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        storage.upload_file(
            bucket=story_bucket,
            object_key=speakers_key,
            src_path=speakers_path,
            content_type="application/json",
        )

    return IdentifySpeakersStageResult(
        speakers_key=speakers_key,
        cache_key=cache_key,
        diarizer_id=result.diarizer_id,
        speaker_count=len(result.speakers),
        turn_count=len(result.turns),
    )
