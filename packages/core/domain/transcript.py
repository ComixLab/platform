"""Stage 3 transcript records."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TranscriptWord:
    """Word-level timestamp and probability emitted by speech-to-text."""

    word: str
    start_ms: int
    end_ms: int
    probability: float


@dataclass(frozen=True)
class TranscriptSegment:
    """Timestamped transcript segment containing word-level alignment."""

    id: int
    start_ms: int
    end_ms: int
    text: str
    words: tuple[TranscriptWord, ...]
    avg_logprob: float | None = None
    no_speech_prob: float | None = None


@dataclass(frozen=True)
class TranscriptResult:
    """Raw transcription output returned by a TranscriptionPort adapter."""

    language: str
    language_probability: float
    duration_ms: int
    model_name: str
    segments: tuple[TranscriptSegment, ...]


@dataclass(frozen=True)
class TranscriptDocument:
    """Versioned transcript artifact persisted for a pipeline job."""

    schema_version: str
    job_id: str
    workspace_id: str
    project_id: str
    audio_key: str
    language: str
    language_probability: float
    duration_ms: int
    model_name: str
    segments: tuple[TranscriptSegment, ...]
