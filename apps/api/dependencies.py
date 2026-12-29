"""Composition root wiring Ports to concrete adapters (Dependency Inversion)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from apps.api.config import Settings
from packages.adapters.auth import ClerkAuthAdapter, DevHeaderAuthAdapter
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryProjectRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.in_memory_exports import InMemoryExportRepository
from packages.core.domain import WORKSPACE_ID_PATTERN, AuthPrincipal
from packages.core.errors import AuthenticationError
from packages.core.ports import (
    AuthProviderPort,
    ExportRepositoryPort,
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
    exports: ExportRepositoryPort
    auth: AuthProviderPort
    db_ping: Callable[[], None] | None = None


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


def _build_auth(cfg: Settings) -> AuthProviderPort:
    if cfg.auth_provider == "clerk":
        parties = frozenset(
            p.strip() for p in cfg.auth_clerk_authorized_parties.split(",") if p.strip()
        )
        return ClerkAuthAdapter(
            issuer=cfg.auth_clerk_issuer,
            jwks_url=cfg.auth_clerk_jwks_url or None,
            audience=cfg.auth_clerk_audience or None,
            authorized_parties=parties or None,
            require_org=cfg.auth_clerk_require_org,
        )
    if cfg.auth_provider == "dev_header":
        if cfg.env not in {"local", "test", "dev"}:
            raise ValueError(
                "COMIXLAB_AUTH_PROVIDER=dev_header is forbidden outside local/test/dev"
            )
        return DevHeaderAuthAdapter()
    raise ValueError(f"Unsupported auth_provider: {cfg.auth_provider!r}")


_Repositories = tuple[
    ProjectRepositoryPort, JobRepositoryPort, ExportRepositoryPort, Callable[[], None] | None
]


def _build_repositories(cfg: Settings) -> _Repositories:
    """Return the project, job and export repositories plus the database ping (if any)."""
    if cfg.repository_backend == "in_memory":
        return (
            InMemoryProjectRepository(),
            InMemoryJobRepository(),
            InMemoryExportRepository(),
            None,
        )
    if cfg.repository_backend != "postgres":
        raise ValueError(f"Unsupported repository_backend: {cfg.repository_backend}")
    database_url = cfg.database_url.get_secret_value()
    if not database_url:
        raise ValueError(
            "COMIXLAB_DATABASE_URL must be set when COMIXLAB_REPOSITORY_BACKEND='postgres'"
        )
    from sqlalchemy.orm import sessionmaker

    from packages.adapters.postgres import (
        PostgresExportRepository,
        PostgresJobRepository,
        PostgresProjectRepository,
        create_db_engine,
        ping_db,
    )

    engine = create_db_engine(database_url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return (
        PostgresProjectRepository(factory),
        PostgresJobRepository(factory),
        PostgresExportRepository(factory),
        partial(ping_db, engine),
    )


def build_container(settings: Settings | None = None) -> Container:
    """Build the application dependency container from typed settings."""
    cfg = settings or Settings()
    projects, jobs, exports, db_ping = _build_repositories(cfg)
    return Container(
        settings=cfg,
        storage=_build_storage(cfg),
        workflow=_build_workflow(cfg),
        projects=projects,
        jobs=jobs,
        exports=exports,
        db_ping=db_ping,
        auth=_build_auth(cfg),
    )


def get_container(request: Request) -> Container:
    """FastAPI dependency returning the active Container."""
    return request.app.state.container  # type: ignore[no-any-return]


_DEFAULT_WORKSPACE_ENVS = frozenset({"local", "test"})

# auto_error=False: auth errors stay our AuthenticationError (401 + WWW-Authenticate).
# The scheme exists so OpenAPI advertises bearer auth and Swagger UI shows "Authorize".
_bearer_scheme = HTTPBearer(auto_error=False, description="Clerk session JWT")


def get_current_principal(
    request: Request,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)] = None,
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
) -> AuthPrincipal:
    """Resolve the authenticated principal for the current request."""
    container = get_container(request)
    if container.settings.auth_provider == "clerk":
        token = bearer.credentials.strip() if bearer is not None else ""
        if not token:
            raise AuthenticationError("Missing or invalid Authorization header")
        return container.auth.verify_bearer_token(token)

    if x_workspace_id is None:
        if container.settings.env in _DEFAULT_WORKSPACE_ENVS:
            workspace_id = "ws_local_dev"
        else:
            raise HTTPException(status_code=400, detail="X-Workspace-Id header is required")
    elif not WORKSPACE_ID_PATTERN.fullmatch(x_workspace_id):
        raise HTTPException(status_code=400, detail="Invalid X-Workspace-Id")
    else:
        workspace_id = x_workspace_id
    return AuthPrincipal(user_id=f"dev_{workspace_id}", workspace_id=workspace_id)


def get_workspace_id(
    request: Request,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
) -> str:
    """Resolve the active workspace_id from the authenticated principal."""
    # Read by the request-log middleware; a contextvar set here would not escape the threadpool.
    request.state.workspace_id = principal.workspace_id
    return principal.workspace_id
