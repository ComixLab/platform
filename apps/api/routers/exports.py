"""Stage 10 export endpoint: fetch the ExportDocument v1.0 manifest for a job."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.dependencies import Container
from apps.api.export_dto import ExportResponse
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import StageName, is_tenant_job_artifact_key
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
exports_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


def _download_and_parse(container: Container, job_id: str, output_key: str) -> ExportResponse:
    with tempfile.TemporaryDirectory(prefix="cxl_api_exp_") as tmp_dir:
        target = Path(tmp_dir) / "export.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=output_key,
                dest_path=target,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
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
