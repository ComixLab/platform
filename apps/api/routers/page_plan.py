"""Page plan retrieval: fetch the Stage 7 PagePlanDocument v1.0 for a job."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.openapi import COMMON_ERRORS
from apps.api.page_plan_dto import PagePlanResponse
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import StageName, is_tenant_job_artifact_key
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
page_plan_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


@page_plan_router.get(
    "/jobs/{job_id}/page-plan",
    response_model=PagePlanResponse,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Page plan has not been built yet."},
        500: {"description": "Stored page plan is corrupt or unavailable."},
    },
)
def get_job_page_plan(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> PagePlanResponse:
    """Return the comic PagePlanDocument v1.0 built by Stage 7 for a job."""
    job = review.require_job(container, workspace_id, job_id)
    stage_run = review.find_stage(job, StageName.PLAN_PAGES)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Page plan has not been built yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "page-plans", stage_run.output_key
    ):
        logger.error("page_plan_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid page plan artifact key")

    with tempfile.TemporaryDirectory(prefix="cxl_api_plan_") as tmp_dir:
        dest = Path(tmp_dir) / "page_plan.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=stage_run.output_key,
                dest_path=dest,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            logger.error("page_plan_artifact_missing", job_id=job.id)
            raise HTTPException(
                status_code=500, detail="Page plan artifact is unavailable"
            ) from exc
        try:
            raw = json.loads(dest.read_text(encoding="utf-8"))
            return PagePlanResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("page_plan_artifact_corrupt", job_id=job.id)
            raise HTTPException(status_code=500, detail="Page plan artifact is corrupt") from exc
