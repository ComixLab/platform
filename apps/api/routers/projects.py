"""Project creation."""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, status

from apps.api.dto import CreateProjectRequest, ProjectResponse, to_project_response
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import Project

projects_router = APIRouter(prefix="/v1/projects", tags=["projects"], responses=COMMON_ERRORS)


@projects_router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: CreateProjectRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> ProjectResponse:
    """Create a tenant-scoped project and store rights attestation."""
    project = Project(
        id=f"prj_{uuid4().hex[:16]}",
        workspace_id=workspace_id,
        title=payload.title,
        description=payload.description,
        rights_attested=payload.rights_attested,
        rights_attestation_version=payload.rights_attestation_version,
        character_notes=payload.character_notes,
        style_notes=payload.style_notes,
    )
    container.projects.create(project)
    return to_project_response(project)
