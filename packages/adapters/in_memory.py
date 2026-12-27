"""In-memory Port adapters for local development and fast unit tests."""

from __future__ import annotations

import math
import threading
from pathlib import Path
from uuid import uuid4

from packages.core.domain import (
    CompletedPart,
    Job,
    JobState,
    MultipartUploadInit,
    PresignedPart,
    Project,
    QueuedStageMessage,
    QueueReceipt,
    SourceAsset,
    StageMessage,
    StageName,
)
from packages.core.errors import StorageObjectNotFoundError


class InMemoryStorageAdapter:
    """StoragePort implementation requiring no external S3/R2 service."""

    def __init__(self, base_url: str = "local-r2://comixlab") -> None:
        self._base_url = base_url.rstrip("/")
        self.active_uploads: dict[str, tuple[str, str, int]] = {}
        self.completed_objects: dict[str, int] = {}
        self._objects: dict[tuple[str, str], bytes] = {}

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

    def put_bytes(self, *, bucket: str, object_key: str, data: bytes) -> None:
        self._objects[(bucket, object_key)] = data

    def download_file(self, *, bucket: str, object_key: str, dest_path: Path) -> int:
        key = (bucket, object_key)
        if key not in self._objects:
            raise StorageObjectNotFoundError(f"Object not found: {bucket}/{object_key}")
        data = self._objects[key]
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(data)
        return len(data)

    def upload_file(
        self,
        *,
        bucket: str,
        object_key: str,
        src_path: Path,
        content_type: str,
    ) -> int:
        del content_type
        data = src_path.read_bytes()
        self._objects[(bucket, object_key)] = data
        return len(data)


class InMemoryWorkflowAdapter:
    """WorkflowPort and QueueConsumerPort implementation capturing StageMessages."""

    def __init__(self) -> None:
        self.enqueued: list[StageMessage] = []
        self._queues: dict[StageName, list[QueuedStageMessage]] = {}
        self.deleted_receipts: list[tuple[StageName, QueueReceipt]] = []
        self._delivery_counts: dict[str, int] = {}
        self.retry_delays: list[tuple[StageName, QueueReceipt, int]] = []

    def enqueue_stage(self, message: StageMessage) -> None:
        self.enqueued.append(message)
        receipt = QueueReceipt(
            message_id=f"msg_{uuid4().hex}",
            pop_receipt=f"pop_{uuid4().hex}",
        )
        self._queues.setdefault(message.stage, []).append(
            QueuedStageMessage(message=message, receipt=receipt)
        )

    def receive_messages(
        self,
        stage: StageName,
        *,
        max_messages: int = 1,
        visibility_timeout: int = 300,
    ) -> list[QueuedStageMessage]:
        del visibility_timeout
        queue = self._queues.get(stage, [])
        batch = queue[:max_messages]
        self._queues[stage] = queue[max_messages:]
        delivered: list[QueuedStageMessage] = []
        for item in batch:
            msg_id = item.receipt.message_id
            count = self._delivery_counts.get(msg_id, 0) + 1
            self._delivery_counts[msg_id] = count
            delivered.append(
                QueuedStageMessage(
                    message=item.message,
                    receipt=item.receipt,
                    dequeue_count=count,
                )
            )
        return delivered

    def delete_message(self, stage: StageName, receipt: QueueReceipt) -> None:
        self.deleted_receipts.append((stage, receipt))

    def set_retry_delay(self, stage: StageName, receipt: QueueReceipt, delay_seconds: int) -> None:
        self.retry_delays.append((stage, receipt, delay_seconds))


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

    def get_latest_asset(self, *, workspace_id: str, project_id: str) -> SourceAsset | None:
        candidates = [
            a
            for (ws, _), a in self._assets.items()
            if ws == workspace_id and a.project_id == project_id
        ]
        return max(candidates, key=lambda a: a.created_at, default=None)


class InMemoryJobRepository:
    """Tenant-scoped in-memory JobRepositoryPort with idempotency lookup."""

    def __init__(self) -> None:
        self._jobs: dict[tuple[str, str], Job] = {}
        self._by_key: dict[tuple[str, str, str], str] = {}
        self._lock = threading.Lock()

    def create(self, job: Job) -> Job:
        existing = self.get_by_idempotency_key(
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            idempotency_key=job.idempotency_key,
        )
        if existing is not None:
            return existing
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
        with self._lock:
            existing = self._jobs.get((job.workspace_id, job.id))
            if existing is not None:
                if existing.state in (JobState.CANCELLED, JobState.SUCCEEDED) or (
                    existing.state == JobState.WAITING_FOR_USER
                    and job.state in (JobState.QUEUED, JobState.RUNNING, JobState.FAILED)
                ):
                    job.state = existing.state
                existing_by_stage = {s.stage: s for s in existing.stages}
                merged = list(existing.stages)
                for incoming in job.stages:
                    prev = existing_by_stage.get(incoming.stage)
                    if prev is None:
                        merged.append(incoming)
                        existing_by_stage[incoming.stage] = incoming
                    elif prev.status == JobState.SUCCEEDED or (
                        prev.status == JobState.WAITING_FOR_USER
                        and incoming.status != JobState.SUCCEEDED
                    ):
                        continue
                    else:
                        prev.status = incoming.status
                        prev.attempt = max(prev.attempt, incoming.attempt)
                        prev.cache_key = incoming.cache_key
                        prev.output_key = incoming.output_key
                        prev.error_code = incoming.error_code
                job.stages = merged
            self._jobs[(job.workspace_id, job.id)] = job
            return job

    def transition_waiting_stage(
        self,
        *,
        workspace_id: str,
        job_id: str,
        stage: StageName,
        new_stage_status: JobState,
        new_job_state: JobState,
        new_output_key: str | None = None,
    ) -> Job | None:
        with self._lock:
            job = self._jobs.get((workspace_id, job_id))
            if job is None or job.state != JobState.WAITING_FOR_USER:
                return None
            stage_run = next((s for s in job.stages if s.stage == stage), None)
            if stage_run is None or stage_run.status != JobState.WAITING_FOR_USER:
                return None
            stage_run.status = new_stage_status
            if new_output_key is not None:
                stage_run.output_key = new_output_key
            job.state = new_job_state
            return job


    def revert_stage_to_waiting(
        self, *, workspace_id: str, job_id: str, stage: StageName,
        expected_output_key: str, previous_output_key: str,
    ) -> Job | None:
        with self._lock:
            job = self._jobs.get((workspace_id, job_id))
            if job is None or job.state != JobState.RUNNING:
                return None
            stage_run = next((s for s in job.stages if s.stage == stage), None)
            if (
                stage_run is None
                or stage_run.status != JobState.SUCCEEDED
                or stage_run.output_key != expected_output_key
            ):
                return None
            stage_run.status, stage_run.output_key = JobState.WAITING_FOR_USER, previous_output_key
            job.state = JobState.WAITING_FOR_USER
            return job
