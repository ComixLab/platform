"""Pydantic v2 HTTP request/response DTOs exported to packages/schemas/generated/openapi.v1.json."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.api.story_dto import StorySignalsDTO
from packages.core.domain import Job, JobState, Project


class CreateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    rights_attested: Literal[True]
    rights_attestation_version: str = Field(min_length=1)
    character_notes: str | None = None
    style_notes: str | None = None


class ProjectResponse(BaseModel):
    id: str
    workspace_id: str
    title: str
    description: str | None
    rights_attested: bool
    rights_attestation_version: str
    created_at: datetime


class InitUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: Literal["video/mp4", "video/quicktime", "video/webm", "video/x-matroska"]
    size_bytes: int = Field(gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    part_size_bytes: int = Field(default=10 * 1024 * 1024, ge=5 * 1024 * 1024)


class PresignedPartDTO(BaseModel):
    part_number: int
    upload_url: str


class InitUploadResponse(BaseModel):
    upload_id: str
    object_key: str
    bucket: str
    expires_in_seconds: int
    parts: list[PresignedPartDTO]


class CompletedPartDTO(BaseModel):
    part_number: int = Field(ge=1)
    etag: str = Field(min_length=1)


class CompleteUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    object_key: str = Field(min_length=1, max_length=1024)
    parts: list[CompletedPartDTO] = Field(min_length=1)


class CompleteUploadResponse(BaseModel):
    asset_id: str
    object_key: str
    job_id: str
    status: Literal["queued"] = "queued"


class StageRunDTO(BaseModel):
    stage: str
    status: JobState
    attempt: int
    output_key: str | None = None
    error_code: str | None = None


class JobResponse(BaseModel):
    id: str
    workspace_id: str
    project_id: str
    state: JobState
    stages: list[StageRunDTO]
    created_at: datetime


class SpeakerClusterDTO(BaseModel):
    speaker_id: str
    suggested_name: str
    segment_count: int
    total_duration_ms: int
    sample_text: str
    sample_start_ms: int
    sample_end_ms: int
    sample_frame_id: str | None = None


class ConfirmCharacterDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    aliases: list[str] = Field(default_factory=list)


class SpeakerMappingDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker_id: str = Field(min_length=1, max_length=64)
    character_id: str | None = Field(default=None, min_length=1, max_length=32)


class SpeakersResponse(BaseModel):
    job_id: str
    status: Literal["awaiting_confirmation", "confirmed"]
    diarizer_id: str
    speakers: list[SpeakerClusterDTO]
    characters: list[ConfirmCharacterDTO]
    mappings: list[SpeakerMappingDTO]
    confirmed_at: str | None = None


class ConfirmSpeakersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    characters: list[ConfirmCharacterDTO] = Field(default_factory=list)
    mappings: list[SpeakerMappingDTO] = Field(default_factory=list)
    signals: StorySignalsDTO | None = None


def to_project_response(project: Project) -> ProjectResponse:
    """Map domain Project entity to HTTP ProjectResponse DTO."""
    return ProjectResponse(
        id=project.id,
        workspace_id=project.workspace_id,
        title=project.title,
        description=project.description,
        rights_attested=project.rights_attested,
        rights_attestation_version=project.rights_attestation_version,
        created_at=project.created_at,
    )


def to_job_response(job: Job) -> JobResponse:
    """Map domain Job entity to HTTP JobResponse DTO."""
    return JobResponse(
        id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        state=job.state,
        stages=[
            StageRunDTO(
                stage=stage.stage.value,
                status=stage.status,
                attempt=stage.attempt,
                output_key=stage.output_key,
                error_code=stage.error_code,
            )
            for stage in job.stages
        ],
        created_at=job.created_at,
    )
