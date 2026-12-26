"""Stage 5 speaker identification and confirmation records."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpeakerTurn:
    """One transcript segment attributed to a speaker cluster."""

    segment_id: int
    start_ms: int
    end_ms: int
    speaker_id: str
    text: str
    confidence: float


@dataclass(frozen=True)
class SpeakerCluster:
    """Summary of one detected speaker cluster presented for user confirmation."""

    speaker_id: str
    suggested_name: str
    segment_count: int
    total_duration_ms: int
    sample_text: str
    sample_start_ms: int
    sample_end_ms: int
    sample_frame_id: str | None = None


@dataclass(frozen=True)
class SpeakerDiarizationResult:
    """Raw speaker diarization output returned by a SpeakerDiarizationPort adapter."""

    diarizer_id: str
    speakers: tuple[SpeakerCluster, ...]
    turns: tuple[SpeakerTurn, ...]


@dataclass(frozen=True)
class ConfirmedCharacter:
    """User-confirmed character definition persisted for StoryDocument generation."""

    id: str
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpeakerMapping:
    """Mapping from a detected speaker cluster ID to a confirmed character ID (or narrator None)."""

    speaker_id: str
    character_id: str | None


@dataclass(frozen=True)
class SpeakerDocument:
    """Versioned speaker identification and user confirmation artifact for a job."""

    schema_version: str
    job_id: str
    workspace_id: str
    project_id: str
    transcript_key: str
    analysis_key: str
    cache_key: str
    diarizer_id: str
    status: str
    speakers: tuple[SpeakerCluster, ...]
    turns: tuple[SpeakerTurn, ...]
    characters: tuple[ConfirmedCharacter, ...] = ()
    mappings: tuple[SpeakerMapping, ...] = ()
    confirmed_at: str | None = None
