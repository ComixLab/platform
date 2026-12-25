"""Hexagonal Port interfaces implemented by packages/adapters/*."""

from __future__ import annotations

from typing import Protocol

from packages.core.domain import (
    AuthPrincipal,
    CompletedPart,
    Job,
    MultipartUploadInit,
    Project,
    SourceAsset,
    StageMessage,
)


class AuthProviderPort(Protocol):
    """Authentication provider port for bearer token verification."""

    def verify_bearer_token(self, token: str) -> AuthPrincipal: ...


class StoragePort(Protocol):
    """Object storage port (Dev: Cloudflare R2 / MinIO S3 API)."""

    def init_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        content_type: str,
        size_bytes: int,
        part_size_bytes: int,
    ) -> MultipartUploadInit: ...

    def complete_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> int: ...

    def abort_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
    ) -> None: ...


class WorkflowPort(Protocol):
    """Pipeline orchestration port (Dev: Azure Storage Queues | Prod: Temporal)."""

    def enqueue_stage(self, message: StageMessage) -> None: ...


class ProjectRepositoryPort(Protocol):
    """Tenant-scoped repository: every query MUST filter by workspace_id."""

    def create(self, project: Project) -> Project: ...

    def get(self, *, workspace_id: str, project_id: str) -> Project | None: ...

    def save_asset(self, asset: SourceAsset) -> SourceAsset: ...


class JobRepositoryPort(Protocol):
    """Tenant-scoped repository: every query MUST filter by workspace_id."""

    def create(self, job: Job) -> Job: ...

    def get(self, *, workspace_id: str, job_id: str) -> Job | None: ...

    def get_by_idempotency_key(
        self, *, workspace_id: str, project_id: str, idempotency_key: str
    ) -> Job | None: ...

    def save(self, job: Job) -> Job: ...
