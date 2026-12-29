"""Stage 10 export domain entities (ExportDocument v1.0)."""

from __future__ import annotations

import dataclasses
import re
import uuid
from pathlib import Path
from typing import Any, Literal

from packages.core.domain.publication import PublicationDocument

EXPORT_SCHEMA_VERSION = "1.0"

ExportFormat = Literal["pdf", "png", "zip"]
ExportTarget = Literal["print", "screen"]
ExporterBackend = Literal["stub", "playwright"]

VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"pdf", "png", "zip"})
VALID_EXPORT_TARGETS: frozenset[str] = frozenset({"print", "screen"})
DEFAULT_EXPORT_FORMATS: tuple[ExportFormat, ...] = ("pdf", "png", "zip")
DEFAULT_EXPORT_TARGET: ExportTarget = "screen"
DEFAULT_EXPORTER_TIMEOUT_S = 300
# Local default only; the shipped API and render images both set COMIXLAB_EXPORTER_BACKEND.
DEFAULT_EXPORTER_BACKEND: ExporterBackend = "stub"

EXPORT_ID_PATTERN = re.compile(r"^exp_[0-9a-f]{12}$")
_EXPORT_ID_HEX_CHARS = 12
DEFAULT_DOWNLOAD_URL_TTL_S = 900


def new_export_id() -> str:
    """Return a fresh export id (``exp_`` + 12 hex chars), matching ``EXPORT_ID_PATTERN``."""
    return f"exp_{uuid.uuid4().hex[:_EXPORT_ID_HEX_CHARS]}"


def export_manifest_key(workspace_id: str, project_id: str, job_id: str, export_id: str) -> str:
    """Deterministic ExportDocument manifest key, so a replay overwrites instead of forking."""
    return f"{workspace_id}/{project_id}/exports/{job_id}/export.{export_id}.v1.json"


EXPORT_CONTENT_TYPES: dict[ExportFormat, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "zip": "application/zip",
}


@dataclasses.dataclass(frozen=True)
class ExportArtifact:
    """Single exported file stored in the exports object-storage bucket."""

    format: ExportFormat
    object_key: str
    content_type: str
    size_bytes: int
    sha256: str
    page_count: int


@dataclasses.dataclass(frozen=True)
class ExportDocument:
    """Stage 10 export manifest referencing rendered PDF/PNG/ZIP artifacts."""

    schema_version: str
    export_id: str
    publication_id: str
    job_id: str
    workspace_id: str
    project_id: str
    publication_key: str
    exporter_id: str
    target: ExportTarget
    page_format: str
    dpi: int
    page_count: int
    artifacts: tuple[ExportArtifact, ...]
    created_at: str


@dataclasses.dataclass(frozen=True)
class ExportRequest:
    """Inputs passed to ``PublicationExporterPort.export``."""

    publication: PublicationDocument
    panel_images: dict[str, Path]
    output_dir: Path
    formats: tuple[ExportFormat, ...] = DEFAULT_EXPORT_FORMATS
    target: ExportTarget = DEFAULT_EXPORT_TARGET
    timeout_seconds: float = float(DEFAULT_EXPORTER_TIMEOUT_S)


@dataclasses.dataclass(frozen=True)
class RenderedExportFile:
    """Local rendered file produced by an exporter adapter before upload."""

    format: ExportFormat
    local_path: Path
    content_type: str
    size_bytes: int
    sha256: str
    page_count: int


@dataclasses.dataclass(frozen=True)
class ExportRenderResult:
    """Result returned by ``PublicationExporterPort.export``."""

    exporter_id: str
    files: tuple[RenderedExportFile, ...]


def export_document_to_dict(doc: ExportDocument) -> dict[str, Any]:
    """Serialize an ExportDocument into the export.v1.json schema shape."""
    return {
        "schema_version": doc.schema_version,
        "export_id": doc.export_id,
        "publication_id": doc.publication_id,
        "job_id": doc.job_id,
        "workspace_id": doc.workspace_id,
        "project_id": doc.project_id,
        "publication_key": doc.publication_key,
        "exporter_id": doc.exporter_id,
        "target": doc.target,
        "page_format": doc.page_format,
        "dpi": doc.dpi,
        "page_count": doc.page_count,
        "artifacts": [
            {
                "format": artifact.format,
                "object_key": artifact.object_key,
                "content_type": artifact.content_type,
                "size_bytes": artifact.size_bytes,
                "sha256": artifact.sha256,
                "page_count": artifact.page_count,
            }
            for artifact in doc.artifacts
        ],
        "created_at": doc.created_at,
    }
