"""Stage 10 export endpoints: status, listing, on-demand export and presigned downloads."""

from __future__ import annotations

import structlog
from fastapi import APIRouter, HTTPException

from apps.api import speaker_review as review
from apps.api.dependencies import Container
from apps.api.export_dto import (
    ExportDownloadResponse,
    ExportListResponse,
    ExportResponse,
    ExportStatusResponse,
    ExportTriggerRequest,
    ExportTriggerResponse,
)
from apps.api.export_service import export_status, list_exports, load_manifest, request_export
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import (
    EXPORT_CONTENT_TYPES,
    EXPORT_ID_PATTERN,
    ExportFormat,
    ExportRecord,
    ExportStatus,
    Job,
    JobState,
    StageName,
    is_tenant_job_artifact_key,
    new_export_id,
)

logger = structlog.get_logger("comixlab.api")
exports_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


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
    return load_manifest(container, job.id, stage_run.output_key)


def _require_export(
    container: Container, workspace_id: str, job_id: str, export_id: str
) -> ExportStatusResponse:
    job = review.require_job(container, workspace_id, job_id)
    if not EXPORT_ID_PATTERN.fullmatch(export_id):
        raise HTTPException(status_code=404, detail="Export not found")
    return export_status(container, job, export_id)


@exports_router.get(
    "/jobs/{job_id}/exports",
    response_model=ExportListResponse,
    responses={404: {"description": "Job not found."}},
)
def get_job_exports(
    job_id: str, workspace_id: WorkspaceDep, container: ContainerDep
) -> ExportListResponse:
    """List a job's exports, newest first, so a reloaded page finds earlier downloads."""
    job = review.require_job(container, workspace_id, job_id)
    return ExportListResponse(exports=list_exports(container, job))


@exports_router.get(
    "/jobs/{job_id}/exports/{export_id}",
    response_model=ExportStatusResponse,
    responses={404: {"description": "Job or export id not found."}},
)
def get_export(
    job_id: str, export_id: str, workspace_id: WorkspaceDep, container: ContainerDep
) -> ExportStatusResponse:
    """Return one export's status (queued, running, succeeded, failed) and its manifest."""
    return _require_export(container, workspace_id, job_id, export_id)


@exports_router.get(
    "/jobs/{job_id}/exports/{export_id}/files/{fmt}",
    response_model=ExportDownloadResponse,
    responses={
        404: {"description": "Job, export or format not found."},
        409: {"description": "Export is not finished, or it failed."},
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
    export = _require_export(container, workspace_id, job_id, export_id)
    manifest = export.manifest
    if manifest is None:
        detail = "Export failed" if export.status == ExportStatus.FAILED else "Export is not ready"
        raise HTTPException(status_code=409, detail=detail)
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


def _new_record(
    container: Container, job: Job, publication_key: str, body: ExportTriggerRequest
) -> ExportRecord:
    return ExportRecord(
        export_id=new_export_id(),
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        job_id=job.id,
        publication_key=publication_key,
        target=body.target,
        formats=tuple(body.formats),
        backend=container.settings.exporter_backend,
    )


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
    """Queue an on-demand export, or return the identical one already queued or rendered."""
    job = review.require_job(container, workspace_id, job_id)
    if job.state == JobState.CANCELLED:
        raise HTTPException(status_code=409, detail="Job is cancelled")
    publication_key = _composed_publication_key(job)
    export = request_export(container, job, _new_record(container, job, publication_key, body))
    return ExportTriggerResponse(
        job_id=job.id,
        export_id=export.export_id,
        publication_key=export.publication_key,
        formats=list(export.formats),
        target=export.target,
        status=export.status,
    )
