"""Pydantic DTOs for Stage 10 export manifests, on-demand triggers and downloads."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from packages.core.domain import (
    DEFAULT_EXPORT_FORMATS,
    DEFAULT_EXPORT_TARGET,
    ExportFormat,
    ExportTarget,
    PageFormatPreset,
)


class ExportArtifactDTO(BaseModel):
    """Metadata for a single rendered PDF, PNG, or ZIP export artifact."""

    model_config = ConfigDict(extra="forbid")

    format: ExportFormat
    object_key: str = Field(..., min_length=1)
    content_type: Literal["application/pdf", "image/png", "application/zip"]
    size_bytes: int = Field(..., ge=1)
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    page_count: int = Field(..., ge=1)


class ExportResponse(BaseModel):
    """Stage 10 ExportDocument v1.0 manifest returned by GET /v1/jobs/{job_id}/export."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    export_id: str = Field(..., min_length=1)
    publication_id: str = Field(..., min_length=1)
    job_id: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    project_id: str = Field(..., min_length=1)
    publication_key: str = Field(..., min_length=1)
    exporter_id: str = Field(..., min_length=1)
    target: ExportTarget
    page_format: PageFormatPreset
    dpi: int = Field(..., ge=72, le=600)
    page_count: int = Field(..., ge=1)
    artifacts: list[ExportArtifactDTO] = Field(..., min_length=1)
    created_at: str = Field(..., min_length=1)


class ExportTriggerRequest(BaseModel):
    """Request body for POST /v1/publications/{job_id}/exports."""

    model_config = ConfigDict(extra="forbid")

    formats: list[ExportFormat] = Field(
        default_factory=lambda: list(DEFAULT_EXPORT_FORMATS), min_length=1, max_length=3
    )
    target: ExportTarget = DEFAULT_EXPORT_TARGET


class ExportTriggerResponse(BaseModel):
    """202 Accepted response; poll GET /v1/jobs/{job_id}/exports/{export_id} for the manifest."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    export_id: str
    publication_key: str
    formats: list[ExportFormat]
    target: ExportTarget
    status: Literal["queued"] = "queued"


class ExportDownloadResponse(BaseModel):
    """Time-limited presigned GET URL for one export artifact."""

    model_config = ConfigDict(extra="forbid")

    url: str
    expires_in_seconds: int = Field(..., ge=1)
    format: ExportFormat
    content_type: str
    size_bytes: int = Field(..., ge=1)
    filename: str
