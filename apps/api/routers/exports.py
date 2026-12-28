"""Stage 10 export endpoints: manifests, on-demand re-export and presigned downloads."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.dependencies import Container
from apps.api.export_dto import (
    ExportDownloadResponse,
    ExportResponse,
    ExportTriggerRequest,
    ExportTriggerResponse,
)
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.adapters.observability import with_trace_context
from packages.core.domain import (
    EXPORT_CONTENT_TYPES,
    EXPORT_ID_PATTERN,
    ExportFormat,
    ExportTarget,
    Job,
    JobState,
    StageMessage,
    StageName,
    export_manifest_key,
    is_tenant_job_artifact_key,
    new_export_id,
)
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
exports_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


def _download_and_parse(
    container: Container, job_id: str, output_key: str, *, missing: HTTPException | None = None
) -> ExportResponse:
    with tempfile.TemporaryDirectory(prefix="cxl_api_exp_") as tmp_dir:
        target = Path(tmp_dir) / "export.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=output_key,
                dest_path=target,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            if missing is not None:
                raise missing from exc
            logger.error("export_artifact_missing", job_id=job_id)
            raise HTTPException(status_code=500, detail="Export manifest unavailable") from exc
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return ExportResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("export_artifact_corrupt", job_id=job_id)
            raise HTTPException(status_code=500, detail="Export manifest corrupt") from exc


@exports_router.get(
    "/jobs/{job_id}/export",
    response_model=ExportResponse,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Publication has not been exported yet."},
        500: {"description": "Stored export manifest is corrupt or unavailable."},
    },
)
def get_job_export(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> ExportResponse:
    """Return the Stage 10 ExportDocument v1.0 manifest (PDF/PNG/ZIP) for a job."""
    job = review.require_job(container, workspace_id, job_id)
    stage_run = review.find_stage(job, StageName.EXPORT)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Publication has not been exported yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "exports", stage_run.output_key
    ):
        logger.error("export_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid export manifest key")
    return _download_and_parse(container, job.id, stage_run.output_key)


def _load_export(
    container: Container, workspace_id: str, job_id: str, export_id: str
) -> ExportResponse:
    """Load the manifest of one export (pipeline or on-demand) by its id; 409 while pending."""
    job = review.require_job(container, workspace_id, job_id)
    if not EXPORT_ID_PATTERN.fullmatch(export_id):
        raise HTTPException(status_code=404, detail="Export not found")
    key = export_manifest_key(job.workspace_id, job.project_id, job.id, export_id)
    pending = HTTPException(status_code=409, detail="Export is not ready yet")
    return _download_and_parse(container, job.id, key, missing=pending)


@exports_router.get(
    "/jobs/{job_id}/exports/{export_id}",
    response_model=ExportResponse,
    responses={
        404: {"description": "Job or export id not found."},
        409: {"description": "Export is queued or still rendering."},
    },
)
def get_export(
    job_id: str, export_id: str, workspace_id: WorkspaceDep, container: ContainerDep
) -> ExportResponse:
    """Return the ExportDocument v1.0 manifest for one export id (409 until it is ready)."""
    return _load_export(container, workspace_id, job_id, export_id)


@exports_router.get(
    "/jobs/{job_id}/exports/{export_id}/files/{fmt}",
    response_model=ExportDownloadResponse,
    responses={
        404: {"description": "Job, export or format not found."},
        409: {"description": "Export is queued or still rendering."},
    },
)
def get_export_download(
    job_id: str,
    export_id: str,
    fmt: ExportFormat,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> ExportDownloadResponse:
    """Return a short-lived presigned URL for one artifact (the API never proxies bytes)."""
    manifest = _load_export(container, workspace_id, job_id, export_id)
    artifact = next((a for a in manifest.artifacts if a.format == fmt), None)
    if artifact is None:
        raise HTTPException(status_code=404, detail="Format not part of this export")
    if not is_tenant_job_artifact_key(
        manifest.workspace_id, manifest.project_id, manifest.job_id, "exports", artifact.object_key
    ):
        logger.error("export_artifact_invalid_key", job_id=job_id)
        raise HTTPException(status_code=500, detail="Invalid export artifact key")
    ttl = container.settings.export_download_url_ttl_s
    filename = f"comic-{export_id}.{fmt}"
    url = container.storage.presign_download(
        bucket=container.settings.media_exports_bucket,
        object_key=artifact.object_key,
        expires_in_seconds=ttl,
        filename=filename,
    )
    return ExportDownloadResponse(
        url=url,
        expires_in_seconds=ttl,
        format=fmt,
        content_type=EXPORT_CONTENT_TYPES[fmt],
        size_bytes=artifact.size_bytes,
        filename=filename,
    )


def _composed_publication_key(job: Job) -> str:
    """Return the job's Stage 9 publication key or raise 409/500."""
    compose_run = review.find_stage(job, StageName.COMPOSE)
    if compose_run is None or not compose_run.output_key:
        raise HTTPException(status_code=409, detail="Publication draft has not been composed yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "publications", compose_run.output_key
    ):
        logger.error("publication_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid publication artifact key")
    return compose_run.output_key


def _enqueue_export(
    container: Container,
    job: Job,
    export_id: str,
    publication_key: str,
    formats: list[ExportFormat],
    target: ExportTarget,
) -> None:
    payload = {
        "publication_key": publication_key,
        "formats": formats,
        "target": target,
        "export_id": export_id,
    }
    message = StageMessage(
        job_id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        stage=StageName.EXPORT,
        idempotency_key=f"{job.id}:export:{export_id}",
        payload=with_trace_context(payload, queue=StageName.EXPORT.value),
    )
    try:
        container.workflow.enqueue_stage(message)
    except Exception as exc:
        logger.error("export_enqueue_failed", job_id=job.id, error_type=type(exc).__name__)
        raise HTTPException(status_code=503, detail="Failed to enqueue export. Try again.") from exc


@exports_router.post(
    "/publications/{job_id}/exports",
    response_model=ExportTriggerResponse,
    status_code=202,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Publication not composed yet, or job cancelled."},
        503: {"description": "Could not enqueue the export."},
    },
)
def request_publication_export(
    job_id: str,
    body: ExportTriggerRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> ExportTriggerResponse:
    """Queue an on-demand Stage 10 export tracked by its own id, independent of the pipeline."""
    job = review.require_job(container, workspace_id, job_id)
    if job.state == JobState.CANCELLED:
        raise HTTPException(status_code=409, detail="Job is cancelled")
    publication_key = _composed_publication_key(job)
    formats = list(dict.fromkeys(body.formats))
    export_id = new_export_id()
    _enqueue_export(container, job, export_id, publication_key, formats, body.target)
    return ExportTriggerResponse(
        job_id=job.id,
        export_id=export_id,
        publication_key=publication_key,
        formats=formats,
        target=body.target,
    )
