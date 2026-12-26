"""Shared FastAPI dependency aliases and tenant guards for route modules."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException

from apps.api.dependencies import Container, get_container, get_workspace_id
from packages.core.domain import Project, is_tenant_source_key

ContainerDep = Annotated[Container, Depends(get_container)]
WorkspaceDep = Annotated[str, Depends(get_workspace_id)]


def require_project(container: Container, *, workspace_id: str, project_id: str) -> Project:
    """Return the tenant's project or raise 404."""
    project = container.projects.get(workspace_id=workspace_id, project_id=project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def require_owned_object_key(workspace_id: str, project_id: str, object_key: str) -> None:
    """Reject object keys outside the caller's tenant/project source prefix."""
    if not is_tenant_source_key(workspace_id, project_id, object_key):
        raise HTTPException(status_code=400, detail="object_key does not belong to this project")
