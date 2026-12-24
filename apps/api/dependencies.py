"""Composition root wiring Ports to concrete adapters (Dependency Inversion)."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, Request

from apps.api.config import Settings
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryProjectRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.core.ports import (
    JobRepositoryPort,
    ProjectRepositoryPort,
    StoragePort,
    WorkflowPort,
)


@dataclass
class Container:
    """Typed dependency container attached to FastAPI application state."""

    settings: Settings
    storage: StoragePort
    workflow: WorkflowPort
    projects: ProjectRepositoryPort
    jobs: JobRepositoryPort


def _build_storage(cfg: Settings) -> StoragePort:
    if cfg.storage_backend == "r2":
        from packages.adapters.r2 import CloudflareR2StorageAdapter

        return CloudflareR2StorageAdapter(
            endpoint_url=cfg.storage_r2_endpoint_url,
            access_key_id=cfg.storage_r2_access_key_id,
            secret_access_key=cfg.storage_r2_secret_access_key,
        )
    return InMemoryStorageAdapter()


def _build_workflow(cfg: Settings) -> WorkflowPort:
    if cfg.workflow_backend == "azure_queue":
        from packages.adapters.azure_queue import AzureStorageQueueWorkflowAdapter

        return AzureStorageQueueWorkflowAdapter(
            account_url=cfg.workflow_azure_queue_account_url,
        )
    return InMemoryWorkflowAdapter()


def build_container(settings: Settings | None = None) -> Container:
    """Build the application dependency container from typed settings."""
    cfg = settings or Settings()
    return Container(
        settings=cfg,
        storage=_build_storage(cfg),
        workflow=_build_workflow(cfg),
        projects=InMemoryProjectRepository(),
        jobs=InMemoryJobRepository(),
    )


def get_container(request: Request) -> Container:
    """FastAPI dependency returning the active Container."""
    return request.app.state.container  # type: ignore[no-any-return]


def get_workspace_id(
    x_workspace_id: str = Header(default="ws_local_dev", alias="X-Workspace-Id"),
) -> str:
    """Resolve active workspace_id (replaced by Clerk AuthProviderPort in R1-Alpha)."""
    return x_workspace_id
