"""Pure domain entities and value objects for ComixLab."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class AuthPrincipal:
    """Authenticated caller identity resolved from request credentials."""

    user_id: str
    workspace_id: str
    email: str | None = None
    org_role: str | None = None


class JobState(StrEnum):
    """Authoritative lifecycle states for jobs and individual stage runs."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_USER = "waiting_for_user"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageName(StrEnum):
    """Canonical pipeline stage identifiers (<product>.<pool>.<stage>)."""

    VALIDATE = "comixlab.media.validate"
    NORMALIZE = "comixlab.media.normalize"
    TRANSCRIBE = "comixlab.ai.transcribe"
    ANALYZE = "comixlab.media.analyze"
    IDENTIFY_SPEAKERS = "comixlab.ai.identify-speakers"
    BUILD_STORY = "comixlab.ai.build-story"
    PLAN_PAGES = "comixlab.ai.plan-pages"
    STYLIZE = "comixlab.media.stylize"
    COMPOSE = "comixlab.render.compose"
    EXPORT = "comixlab.render.export"


@dataclass(frozen=True)
class PresignedPart:
    """Presigned upload URL for a single multipart segment."""

    part_number: int
    upload_url: str


@dataclass(frozen=True)
class CompletedPart:
    """Client-reported part number and ETag returned by object storage."""

    part_number: int
    etag: str


@dataclass(frozen=True)
class MultipartUploadInit:
    """Result of initializing a direct-to-storage multipart upload."""

    upload_id: str
    bucket: str
    object_key: str
    expires_in_seconds: int
    parts: list[PresignedPart]


@dataclass(frozen=True)
class StageMessage:
    """Idempotent queue envelope dispatched to worker pools."""

    job_id: str
    workspace_id: str
    project_id: str
    stage: StageName
    idempotency_key: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class StageRun:
    """Checkpoint state for one pipeline stage inside a Job."""

    stage: StageName
    status: JobState = JobState.QUEUED
    attempt: int = 0
    cache_key: str | None = None
    output_key: str | None = None
    error_code: str | None = None


@dataclass
class Project:
    """Tenant-scoped ComixLab project with explicit rights attestation."""

    id: str
    workspace_id: str
    title: str
    rights_attested: bool
    rights_attestation_version: str
    description: str | None = None
    character_notes: str | None = None
    style_notes: str | None = None
    created_at: datetime = field(default_factory=utc_now)


@dataclass
class SourceAsset:
    """Validated or uploaded source video metadata."""

    id: str
    workspace_id: str
    project_id: str
    object_key: str
    content_type: str
    size_bytes: int
    sha256: str | None = None
    created_at: datetime = field(default_factory=utc_now)


@dataclass
class Job:
    """Pipeline execution record tracking stage-by-stage checkpoints."""

    id: str
    workspace_id: str
    project_id: str
    idempotency_key: str
    state: JobState = JobState.QUEUED
    stages: list[StageRun] = field(default_factory=list)
    created_at: datetime = field(default_factory=utc_now)


MAX_FILENAME_LENGTH = 255
MAX_OBJECT_KEY_LENGTH = 1024
WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def build_tenant_object_key(
    workspace_id: str, project_id: str, filename: str, *, upload_token: str = ""
) -> str:
    """Build a tenant-isolated object key prefixed with <workspace_id>/<project_id>/.

    A per-upload ``upload_token`` segment stops a same-name re-upload from silently
    replacing an already validated source object.
    """
    safe_name = filename.strip().replace("\\", "/").split("/")[-1]
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("filename must not be empty")
    if len(safe_name) > MAX_FILENAME_LENGTH:
        raise ValueError("filename is too long")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in safe_name):
        raise ValueError("filename contains control characters")
    token = f"{upload_token}/" if upload_token else ""
    return f"{workspace_id}/{project_id}/source/{token}{safe_name}"


def is_tenant_source_key(workspace_id: str, project_id: str, object_key: str) -> bool:
    """Return True only if ``object_key`` lives under this tenant's project source prefix.

    Clients echo object keys back on complete/abort; without this check they could
    reference another tenant's objects.
    """
    if not object_key or len(object_key) > MAX_OBJECT_KEY_LENGTH:
        return False
    prefix = f"{workspace_id}/{project_id}/source/"
    if not object_key.startswith(prefix):
        return False
    # Keys are always '<prefix><single filename>' (see build_tenant_object_key), so the
    # remainder must be one non-reserved name with no separators or control characters.
    name = object_key[len(prefix) :]
    token, sep, rest = name.partition("/")
    if sep:  # optional single per-upload token segment: <12 hex>/<name>
        if len(token) != 12 or any(c not in "0123456789abcdef" for c in token):
            return False
        name = rest
    if not name or name in {".", ".."} or len(name) > MAX_FILENAME_LENGTH:
        return False
    return not any(ch in "/\\" or ord(ch) < 32 or ord(ch) == 127 for ch in name)


@dataclass(frozen=True)
class MediaProbe:
    """Technical metadata extracted from a media file via ffprobe."""

    format_name: str
    video_codec: str | None
    width: int
    height: int
    duration_ms: int
    fps: float
    has_audio: bool
    rotation_deg: int = 0


@dataclass(frozen=True)
class MediaNormalizeOutput:
    """Byte sizes and frame rate produced by media normalization."""

    video_bytes: int
    audio_bytes: int
    normalized_fps: int


@dataclass(frozen=True)
class QueueReceipt:
    """Opaque acknowledgement handle for a received queue message."""

    message_id: str
    pop_receipt: str


@dataclass(frozen=True)
class QueuedStageMessage:
    """A stage message paired with its queue acknowledgement receipt."""

    message: StageMessage
    receipt: QueueReceipt
    dequeue_count: int = 1


def working_prefix(workspace_id: str, project_id: str, job_id: str) -> str:
    """Return the object-key prefix (no trailing slash) for a job's working artifacts."""
    return f"{workspace_id}/{project_id}/working/{job_id}"


def is_tenant_working_key(
    workspace_id: str,
    project_id: str,
    job_id: str,
    object_key: str,
) -> bool:
    """Return True only if ``object_key`` lives under this job's working prefix."""
    if not object_key or len(object_key) > MAX_OBJECT_KEY_LENGTH:
        return False
    prefix = f"{working_prefix(workspace_id, project_id, job_id)}/"
    if not object_key.startswith(prefix):
        return False
    name = object_key[len(prefix) :]
    if not name or name in {".", ".."} or len(name) > MAX_FILENAME_LENGTH:
        return False
    return not any(ch in "/\\" or ord(ch) < 32 or ord(ch) == 127 for ch in name)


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


def is_tenant_job_artifact_key(
    workspace_id: str,
    project_id: str,
    job_id: str,
    category: str,
    object_key: str,
) -> bool:
    """Return True only if ``object_key`` lives under <ws>/<project>/<category>/<job>/<file>."""
    if not object_key or len(object_key) > MAX_OBJECT_KEY_LENGTH:
        return False
    prefix = f"{workspace_id}/{project_id}/{category}/{job_id}/"
    if not object_key.startswith(prefix):
        return False
    name = object_key[len(prefix) :]
    if not name or name in {".", ".."} or len(name) > MAX_FILENAME_LENGTH:
        return False
    return not any(ch in "/\\" or ord(ch) < 32 or ord(ch) == 127 for ch in name)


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
