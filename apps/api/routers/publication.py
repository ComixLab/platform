"""Publication draft retrieval: fetch the Stage 9 PublicationDocument v1.0 for a job."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.dependencies import Container
from apps.api.openapi import COMMON_ERRORS
from apps.api.publication_dto import PublicationResponse
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import StageName, is_tenant_job_artifact_key
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")
publication_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


def _download_and_parse(container: Container, job_id: str, output_key: str) -> PublicationResponse:
    with tempfile.TemporaryDirectory(prefix="cxl_api_pub_") as tmp_dir:
        target = Path(tmp_dir) / "publication.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=output_key,
                dest_path=target,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            logger.error("publication_artifact_missing", job_id=job_id)
            raise HTTPException(status_code=500, detail="Publication artifact unavailable") from exc
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return PublicationResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("publication_artifact_corrupt", job_id=job_id)
            raise HTTPException(status_code=500, detail="Publication artifact corrupt") from exc


@publication_router.get(
    "/jobs/{job_id}/publication",
    response_model=PublicationResponse,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Publication draft has not been composed yet."},
        500: {"description": "Stored publication draft is corrupt or unavailable."},
    },
)
def get_job_publication(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> PublicationResponse:
    """Return the editable comic PublicationDocument v1.0 built by Stage 9 for a job."""
    job = review.require_job(container, workspace_id, job_id)
    stage_run = review.find_stage(job, StageName.COMPOSE)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Publication draft has not been composed yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "publications", stage_run.output_key
    ):
        logger.error("publication_artifact_invalid_key", job_id=job.id)
        raise HTTPException(status_code=500, detail="Invalid publication artifact key")
    return _download_and_parse(container, job.id, stage_run.output_key)
