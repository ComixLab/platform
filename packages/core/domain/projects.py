"""Projects, source assets, and multipart upload value objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from packages.core.domain.common import utc_now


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
