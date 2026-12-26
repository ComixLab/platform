"""Deserialize upstream stage artifacts (transcript.v1.json, analysis.v1.json) into domain records.

Malformed documents are a permanent input fault: retrying the same bytes cannot succeed.
"""

from __future__ import annotations

from typing import Any

from packages.core.domain import (
    CandidateFrame,
    FaceBox,
    MediaAnalysisDocument,
    ShotBoundary,
    TranscriptDocument,
    TranscriptSegment,
    TranscriptWord,
)
from packages.core.errors import PermanentStageError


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


def parse_transcript(raw: dict[str, Any]) -> TranscriptDocument:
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


def parse_analysis(raw: dict[str, Any]) -> MediaAnalysisDocument:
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
