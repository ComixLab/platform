"""Job start (idempotent) and progress."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status

from apps.api.dto import JobResponse, to_job_response
from apps.api.job_starter import create_initial_job
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep, require_project

jobs_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


@jobs_router.post(
    "/projects/{project_id}/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"description": "Project not found."},
        409: {"description": "No source video uploaded yet."},
    },
)
def start_job(
    project_id: str,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> JobResponse:
    """Start a generation job idempotently via Idempotency-Key."""
    require_project(container, workspace_id=workspace_id, project_id=project_id)
    existing = container.jobs.get_by_idempotency_key(
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        return to_job_response(existing)

    asset = container.projects.get_latest_asset(workspace_id=workspace_id, project_id=project_id)
    if asset is None:
        raise HTTPException(status_code=409, detail="Upload a source video before starting a job")
    job = create_initial_job(
        container,
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=idempotency_key,
        payload={"asset_id": asset.id, "object_key": asset.object_key},
    )
    return to_job_response(job)


@jobs_router.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    responses={404: {"description": "Job not found."}},
)
def get_job(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> JobResponse:
    """Fetch tenant-scoped job progress and stage checkpoints."""
    job = container.jobs.get(workspace_id=workspace_id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return to_job_response(job)
