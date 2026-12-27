"""Stage 6 StoryDocument v1.0 domain models (format-neutral comic/magazine/book source)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from packages.core.domain.speakers import ConfirmedCharacter

# Story-building policy defaults: single source for adapter defaults and worker settings.
DEFAULT_SCENE_PAUSE_MS = 2500
DEFAULT_MAX_FRAMES_PER_BEAT = 3
STUB_MAX_FRAMES_PER_BEAT = 1


@dataclass(frozen=True)
class StorySource:
    """Source media reference recorded in StoryDocumentV1."""

    id: str
    duration_ms: int
    type: Literal["video"] = "video"


@dataclass(frozen=True)
class StoryTimeRange:
    """User-provided time range signal (must_include or must_exclude)."""

    start_ms: int
    end_ms: int
    note: str | None = None


@dataclass(frozen=True)
class StorySignals:
    """User editorial signals guiding beat inclusion and scene importance."""

    must_include: tuple[StoryTimeRange, ...] = ()
    must_exclude: tuple[StoryTimeRange, ...] = ()


@dataclass(frozen=True)
class StoryBeat:
    """One dialogue or narrative beat inside a StoryScene."""

    id: str
    start_ms: int
    end_ms: int
    speaker: str | None
    original_text: str
    language: str
    confidence: float
    candidate_frames: tuple[str, ...] = ()


@dataclass(frozen=True)
class StoryScene:
    """A coherent sequence of beats scored for narrative importance."""

    id: str
    summary: str
    importance: float
    reason: str
    beats: tuple[StoryBeat, ...] = ()


@dataclass(frozen=True)
class StoryDocument:
    """Format-neutral StoryDocument v1.0 shared by comic, magazine, and book composers."""

    source: StorySource
    characters: tuple[ConfirmedCharacter, ...] = ()
    signals: StorySignals = StorySignals()
    scenes: tuple[StoryScene, ...] = ()
    schema_version: Literal["1.0"] = "1.0"


@dataclass(frozen=True)
class StoryBuildResult:
    """Output returned by a StoryBuilderPort adapter."""

    builder_id: str
    document: StoryDocument


def _time_range_to_dict(item: StoryTimeRange) -> dict[str, Any]:
    out: dict[str, Any] = {"start_ms": item.start_ms, "end_ms": item.end_ms}
    if item.note is not None:
        out["note"] = item.note
    return out


def _beat_to_dict(beat: StoryBeat) -> dict[str, Any]:
    return {
        "id": beat.id,
        "start_ms": beat.start_ms,
        "end_ms": beat.end_ms,
        "speaker": beat.speaker,
        "original_text": beat.original_text,
        "language": beat.language,
        "confidence": beat.confidence,
        "candidate_frames": list(beat.candidate_frames),
    }


def _scene_to_dict(scene: StoryScene) -> dict[str, Any]:
    return {
        "id": scene.id,
        "summary": scene.summary,
        "importance": scene.importance,
        "reason": scene.reason,
        "beats": [_beat_to_dict(beat) for beat in scene.beats],
    }


def story_document_to_dict(doc: StoryDocument) -> dict[str, Any]:
    """Serialize StoryDocument strictly conforming to story_document.v1.schema.json."""
    return {
        "schema_version": doc.schema_version,
        "source": {
            "type": doc.source.type,
            "id": doc.source.id,
            "duration_ms": doc.source.duration_ms,
        },
        "characters": [
            {"id": c.id, "name": c.name, "aliases": list(c.aliases)} for c in doc.characters
        ],
        "signals": {
            "must_include": [_time_range_to_dict(r) for r in doc.signals.must_include],
            "must_exclude": [_time_range_to_dict(r) for r in doc.signals.must_exclude],
        },
        "scenes": [_scene_to_dict(scene) for scene in doc.scenes],
    }
