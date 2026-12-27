"""Story document retrieval: fetch the Stage 6 StoryDocument v1.0 for a job."""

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
from apps.api.story_dto import StoryDocumentResponse
from packages.core.domain import StageName, is_tenant_job_artifact_key
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
story_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


@story_router.get(
    "/jobs/{job_id}/story",
    response_model=StoryDocumentResponse,
    response_model_exclude_unset=True,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Story document has not been built yet."},
        500: {"description": "Stored story document is corrupt."},
    },
)
def get_job_story(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> StoryDocumentResponse:
    """Return the format-neutral StoryDocument v1.0 built by Stage 6 for a job."""
    job = review.require_job(container, workspace_id, job_id)
    stage_run = review.find_stage(job, StageName.BUILD_STORY)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Story document has not been built yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "stories", stage_run.output_key
    ):
        logger.error("story_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid story artifact key")

    with tempfile.TemporaryDirectory(prefix="cxl_api_story_") as tmp_dir:
        dest = Path(tmp_dir) / "story.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=stage_run.output_key,
                dest_path=dest,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            logger.error("story_artifact_missing", job_id=job.id)
            raise HTTPException(status_code=500, detail="Story artifact is unavailable") from exc
        try:
            raw = json.loads(dest.read_text(encoding="utf-8"))
            return StoryDocumentResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("story_artifact_corrupt", job_id=job.id)
            raise HTTPException(status_code=500, detail="Story artifact is corrupt") from exc
