"""In-memory Port adapters for local development and fast unit tests."""

from __future__ import annotations

import math
from uuid import uuid4

from packages.core.domain import (
    CompletedPart,
    Job,
    MultipartUploadInit,
    PresignedPart,
    Project,
    SourceAsset,
    StageMessage,
)


class InMemoryStorageAdapter:
    """StoragePort implementation requiring no external S3/R2 service."""

    def __init__(self, base_url: str = "local-r2://comixlab") -> None:
        self._base_url = base_url.rstrip("/")
        self.active_uploads: dict[str, tuple[str, str, int]] = {}
        self.completed_objects: dict[str, int] = {}

    def init_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        content_type: str,
        size_bytes: int,
        part_size_bytes: int,
    ) -> MultipartUploadInit:
        upload_id = f"upl_{uuid4().hex}"
        part_count = max(1, math.ceil(size_bytes / part_size_bytes))
        parts = [
            PresignedPart(
                part_number=index,
                upload_url=(
                    f"{self._base_url}/{bucket}/{object_key}"
                    f"?uploadId={upload_id}&partNumber={index}"
                ),
            )
            for index in range(1, part_count + 1)
        ]
        self.active_uploads[upload_id] = (bucket, object_key, size_bytes)
        return MultipartUploadInit(
            upload_id=upload_id,
            bucket=bucket,
            object_key=object_key,
            expires_in_seconds=3600,
            parts=parts,
        )

    def complete_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> int:
        if upload_id not in self.active_uploads:
            raise KeyError(f"Unknown upload_id: {upload_id}")
        stored_bucket, stored_key, size_bytes = self.active_uploads.pop(upload_id)
        if stored_bucket != bucket or stored_key != object_key:
            raise ValueError("upload_id does not match bucket/object_key")
        if not parts:
            raise ValueError("parts must not be empty")
        self.completed_objects[f"{bucket}/{object_key}"] = size_bytes
        return size_bytes

    def abort_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
    ) -> None:
        self.active_uploads.pop(upload_id, None)


class InMemoryWorkflowAdapter:
    """WorkflowPort implementation capturing enqueued StageMessages."""

    def __init__(self) -> None:
        self.enqueued: list[StageMessage] = []

    def enqueue_stage(self, message: StageMessage) -> None:
        self.enqueued.append(message)


class InMemoryProjectRepository:
    """Tenant-scoped in-memory ProjectRepositoryPort."""

    def __init__(self) -> None:
        self._projects: dict[tuple[str, str], Project] = {}
        self._assets: dict[tuple[str, str], SourceAsset] = {}

    def create(self, project: Project) -> Project:
        self._projects[(project.workspace_id, project.id)] = project
        return project

    def get(self, *, workspace_id: str, project_id: str) -> Project | None:
        return self._projects.get((workspace_id, project_id))

    def save_asset(self, asset: SourceAsset) -> SourceAsset:
        self._assets[(asset.workspace_id, asset.id)] = asset
        return asset


class InMemoryJobRepository:
    """Tenant-scoped in-memory JobRepositoryPort with idempotency lookup."""

    def __init__(self) -> None:
        self._jobs: dict[tuple[str, str], Job] = {}
        self._by_key: dict[tuple[str, str, str], str] = {}

    def create(self, job: Job) -> Job:
        self._jobs[(job.workspace_id, job.id)] = job
        self._by_key[(job.workspace_id, job.project_id, job.idempotency_key)] = job.id
        return job

    def get(self, *, workspace_id: str, job_id: str) -> Job | None:
        return self._jobs.get((workspace_id, job_id))

    def get_by_idempotency_key(
        self, *, workspace_id: str, project_id: str, idempotency_key: str
    ) -> Job | None:
        job_id = self._by_key.get((workspace_id, project_id, idempotency_key))
        return self._jobs.get((workspace_id, job_id)) if job_id else None

    def save(self, job: Job) -> Job:
        self._jobs[(job.workspace_id, job.id)] = job
        return job
