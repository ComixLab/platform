"""Composition root wiring Ports to concrete adapters (Dependency Inversion)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request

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
            access_key_id=cfg.storage_r2_access_key_id.get_secret_value(),
            secret_access_key=cfg.storage_r2_secret_access_key.get_secret_value(),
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
    if cfg.repository_backend == "postgres":
        database_url = cfg.database_url.get_secret_value()
        if not database_url:
            raise ValueError(
                "COMIXLAB_DATABASE_URL must be set when COMIXLAB_REPOSITORY_BACKEND='postgres'"
            )
        from sqlalchemy.orm import sessionmaker

        from packages.adapters.postgres import (
            PostgresJobRepository,
            PostgresProjectRepository,
            create_db_engine,
        )

        engine = create_db_engine(database_url)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        projects: ProjectRepositoryPort = PostgresProjectRepository(session_factory)
        jobs: JobRepositoryPort = PostgresJobRepository(session_factory)
    elif cfg.repository_backend == "in_memory":
        projects = InMemoryProjectRepository()
        jobs = InMemoryJobRepository()
    else:
        raise ValueError(f"Unsupported repository_backend: {cfg.repository_backend}")
    return Container(
        settings=cfg,
        storage=_build_storage(cfg),
        workflow=_build_workflow(cfg),
        projects=projects,
        jobs=jobs,
    )


def get_container(request: Request) -> Container:
    """FastAPI dependency returning the active Container."""
    return request.app.state.container  # type: ignore[no-any-return]


_WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DEFAULT_WORKSPACE_ENVS = frozenset({"local", "test"})


def get_workspace_id(
    request: Request,
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
) -> str:
    """Resolve and validate the active workspace_id.

    INTERIM: the id is still client-supplied until the Clerk AuthProviderPort lands,
    so it is only a tenant selector, not proof of membership. To limit exposure the
    default workspace is allowed only in local/test, and the value must match a strict
    pattern because it is embedded in storage object keys.
    """
    if x_workspace_id is None:
        env = get_container(request).settings.env
        if env in _DEFAULT_WORKSPACE_ENVS:
            return "ws_local_dev"
        raise HTTPException(status_code=400, detail="X-Workspace-Id header is required")
    if not _WORKSPACE_ID_PATTERN.fullmatch(x_workspace_id):
        raise HTTPException(status_code=400, detail="Invalid X-Workspace-Id")
    return x_workspace_id
