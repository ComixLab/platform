"""Stage 4 visual analysis records."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FaceBox:
    """Detected face bounding box in normalized or pixel coordinates with confidence score."""

    x: float
    y: float
    w: float
    h: float
    confidence: float


@dataclass(frozen=True)
class ShotBoundary:
    """Detected shot boundary interval and its associated candidate frame identifiers."""

    shot_id: str
    start_ms: int
    end_ms: int
    candidate_frame_ids: tuple[str, ...]


@dataclass(frozen=True)
class ExtractedFrame:
    """Local candidate frame metadata emitted by a MediaAnalysisPort adapter."""

    frame_id: str
    timestamp_ms: int
    shot_id: str
    local_filename: str
    sharpness_score: float
    width: int
    height: int
    faces: tuple[FaceBox, ...]
    has_text_overlay: bool | None = None


@dataclass(frozen=True)
class CandidateFrame:
    """Uploaded candidate frame metadata referencing its durable object key."""

    frame_id: str
    timestamp_ms: int
    shot_id: str
    object_key: str
    sharpness_score: float
    width: int
    height: int
    faces: tuple[FaceBox, ...]
    has_text_overlay: bool | None = None


@dataclass(frozen=True)
class MediaAnalysisResult:
    """Raw visual analysis output returned by a MediaAnalysisPort adapter."""

    duration_ms: int
    analyzer_id: str
    shots: tuple[ShotBoundary, ...]
    frames: tuple[ExtractedFrame, ...]


@dataclass(frozen=True)
class MediaAnalysisDocument:
    """Versioned media analysis artifact persisted for a pipeline job."""

    schema_version: str
    job_id: str
    workspace_id: str
    project_id: str
    working_copy_key: str
    cache_key: str
    analyzer_id: str
    duration_ms: int
    shots: tuple[ShotBoundary, ...]
    frames: tuple[CandidateFrame, ...]
