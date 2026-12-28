"""Stylized panels retrieval: fetch the Stage 8 StylizedPanelsDocument v1.0 for a job."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from apps.api.stylized_panels_dto import StylizedPanelsResponse
from packages.core.domain import StageName, is_tenant_job_artifact_key
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
stylized_panels_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


@stylized_panels_router.get(
    "/jobs/{job_id}/stylized-panels",
    response_model=StylizedPanelsResponse,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Panels have not been stylized yet."},
        500: {"description": "Stored stylized panels manifest is corrupt or unavailable."},
    },
)
def get_job_stylized_panels(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> StylizedPanelsResponse:
    """Return the comic StylizedPanelsDocument v1.0 built by Stage 8 for a job."""
    job = review.require_job(container, workspace_id, job_id)
    stage_run = review.find_stage(job, StageName.STYLIZE)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Panels have not been stylized yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "stylized", stage_run.output_key
    ):
        logger.error("stylized_panels_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid stylized panels artifact key")

    with tempfile.TemporaryDirectory(prefix="cxl_api_stylized_") as tmp_dir:
        dest = Path(tmp_dir) / "stylized.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=stage_run.output_key,
                dest_path=dest,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            logger.error("stylized_panels_artifact_missing", job_id=job.id)
            raise HTTPException(
                status_code=500, detail="Stylized panels artifact is unavailable"
            ) from exc
        try:
            raw = json.loads(dest.read_text(encoding="utf-8"))
            return StylizedPanelsResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("stylized_panels_artifact_corrupt", job_id=job.id)
            raise HTTPException(
                status_code=500, detail="Stylized panels artifact is corrupt"
            ) from exc
