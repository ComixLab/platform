"""Deserialize upstream stage artifacts (transcript, analysis, speakers) into domain records.

Malformed documents are a permanent input fault: retrying the same bytes cannot succeed.
"""

from __future__ import annotations

from typing import Any

from packages.core.domain import (
    CandidateFrame,
    ConfirmedCharacter,
    FaceBox,
    MediaAnalysisDocument,
    ShotBoundary,
    SpeakerCluster,
    SpeakerDocument,
    SpeakerMapping,
    SpeakerTurn,
    StoryBeat,
    StoryDocument,
    StoryScene,
    StorySignals,
    StorySource,
    StoryTimeRange,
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
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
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
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PermanentStageError(f"Malformed analysis document: {exc}") from exc


def _parse_speaker_cluster(raw_cluster: dict[str, Any]) -> SpeakerCluster:
    sample_frame = raw_cluster.get("sample_frame_id")
    return SpeakerCluster(
        speaker_id=str(raw_cluster["speaker_id"]),
        suggested_name=str(raw_cluster["suggested_name"]),
        segment_count=int(raw_cluster["segment_count"]),
        total_duration_ms=int(raw_cluster["total_duration_ms"]),
        sample_text=str(raw_cluster["sample_text"]),
        sample_start_ms=int(raw_cluster["sample_start_ms"]),
        sample_end_ms=int(raw_cluster["sample_end_ms"]),
        sample_frame_id=str(sample_frame) if sample_frame is not None else None,
    )


def _parse_speaker_turn(raw_turn: dict[str, Any]) -> SpeakerTurn:
    return SpeakerTurn(
        segment_id=int(raw_turn["segment_id"]),
        start_ms=int(raw_turn["start_ms"]),
        end_ms=int(raw_turn["end_ms"]),
        speaker_id=str(raw_turn["speaker_id"]),
        text=str(raw_turn["text"]),
        confidence=float(raw_turn["confidence"]),
    )


def _parse_confirmed_character(raw_char: dict[str, Any]) -> ConfirmedCharacter:
    return ConfirmedCharacter(
        id=str(raw_char["id"]),
        name=str(raw_char["name"]),
        aliases=tuple(str(alias) for alias in raw_char.get("aliases", [])),
    )


def _parse_speaker_mapping(raw_map: dict[str, Any]) -> SpeakerMapping:
    char_id = raw_map.get("character_id")
    return SpeakerMapping(
        speaker_id=str(raw_map["speaker_id"]),
        character_id=str(char_id) if char_id is not None else None,
    )


def parse_speakers(raw: dict[str, Any]) -> SpeakerDocument:
    """Deserialize speakers.confirmed.*.v1.json into a SpeakerDocument domain record."""
    try:
        confirmed_at = raw.get("confirmed_at")
        return SpeakerDocument(
            schema_version=str(raw["schema_version"]),
            job_id=str(raw["job_id"]),
            workspace_id=str(raw["workspace_id"]),
            project_id=str(raw["project_id"]),
            transcript_key=str(raw["transcript_key"]),
            analysis_key=str(raw["analysis_key"]),
            cache_key=str(raw["cache_key"]),
            diarizer_id=str(raw["diarizer_id"]),
            status=str(raw["status"]),
            speakers=tuple(_parse_speaker_cluster(c) for c in raw["speakers"]),
            turns=tuple(_parse_speaker_turn(t) for t in raw["turns"]),
            characters=tuple(_parse_confirmed_character(c) for c in raw.get("characters", [])),
            mappings=tuple(_parse_speaker_mapping(m) for m in raw.get("mappings", [])),
            confirmed_at=str(confirmed_at) if confirmed_at is not None else None,
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PermanentStageError(f"Malformed speakers document: {exc}") from exc


def _parse_story_time_range(raw_range: dict[str, Any]) -> StoryTimeRange:
    note_raw = raw_range.get("note")
    return StoryTimeRange(
        start_ms=int(raw_range["start_ms"]),
        end_ms=int(raw_range["end_ms"]),
        note=str(note_raw) if note_raw is not None else None,
    )


def _parse_story_beat(raw_beat: dict[str, Any]) -> StoryBeat:
    speaker_raw = raw_beat.get("speaker")
    return StoryBeat(
        id=str(raw_beat["id"]),
        start_ms=int(raw_beat["start_ms"]),
        end_ms=int(raw_beat["end_ms"]),
        speaker=str(speaker_raw) if speaker_raw is not None else None,
        original_text=str(raw_beat["original_text"]),
        language=str(raw_beat["language"]),
        confidence=float(raw_beat["confidence"]),
        candidate_frames=tuple(str(fid) for fid in raw_beat.get("candidate_frames", [])),
    )


def _parse_story_scene(raw_scene: dict[str, Any]) -> StoryScene:
    return StoryScene(
        id=str(raw_scene["id"]),
        summary=str(raw_scene["summary"]),
        importance=float(raw_scene["importance"]),
        reason=str(raw_scene["reason"]),
        beats=tuple(_parse_story_beat(b) for b in raw_scene["beats"]),
    )


def parse_story(raw: dict[str, Any]) -> StoryDocument:
    """Deserialize story.<token>.v1.json into a StoryDocument domain record."""
    try:
        if raw["schema_version"] != "1.0":
            raise ValueError(f"Unsupported story schema_version: {raw['schema_version']!r}")
        src = raw["source"]
        if src.get("type") != "video":
            raise ValueError(f"Unsupported story source type: {src.get('type')!r}")
        sig = raw["signals"]
        return StoryDocument(
            schema_version="1.0",
            source=StorySource(id=str(src["id"]), duration_ms=int(src["duration_ms"])),
            characters=tuple(_parse_confirmed_character(c) for c in raw["characters"]),
            signals=StorySignals(
                must_include=tuple(_parse_story_time_range(r) for r in sig["must_include"]),
                must_exclude=tuple(_parse_story_time_range(r) for r in sig["must_exclude"]),
            ),
            scenes=tuple(_parse_story_scene(s) for s in raw["scenes"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise PermanentStageError(f"Malformed story document: {exc}") from exc
