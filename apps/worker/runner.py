"""Idempotent stage runner dispatching validate and normalize pipeline stages."""

from __future__ import annotations

import json
import logging

from apps.worker.stages.normalize import run_normalize_stage
from apps.worker.stages.validate import run_validate_stage
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.ports import (
    JobRepositoryPort,
    MediaProcessorPort,
    StoragePort,
    WorkflowPort,
)

logger = logging.getLogger("comixlab.worker")


def _log_event(message: StageMessage, event: str, **extra: object) -> None:
    """Emit structured JSON log without secrets, tokens, or raw user content."""
    record = {
        "event": event,
        "workspace_id": message.workspace_id,
        "project_id": message.project_id,
        "job_id": message.job_id,
        "stage": message.stage.value,
        **extra,
    }
    logger.info(json.dumps(record))


class StageRunner:
    """Executes queued pipeline stages with checkpointing and idempotency."""

    def __init__(
        self,
        *,
        jobs: JobRepositoryPort,
        workflow: WorkflowPort,
        storage: StoragePort,
        media: MediaProcessorPort,
        source_bucket: str = "cxl-source-videos-dev",
        working_bucket: str = "cxl-working-media-dev",
        min_duration_ms: int = 1_000,
        max_duration_ms: int = 1_800_000,
        max_dimension: int = 4096,
        target_fps: int = 30,
    ) -> None:
        self._jobs = jobs
        self._workflow = workflow
        self._storage = storage
        self._media = media
        self._source_bucket = source_bucket
        self._working_bucket = working_bucket
        self._min_duration_ms = min_duration_ms
        self._max_duration_ms = max_duration_ms
        self._max_dimension = max_dimension
        self._target_fps = target_fps

    def handle(self, message: StageMessage) -> None:
        """Process a single StageMessage, skipping stages that already succeeded."""
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None:
            raise LookupError(f"Job not found: {message.job_id}")

        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if stage_run.status == JobState.SUCCEEDED:
            _log_event(message, "stage_skipped_already_succeeded")
            return

        job.state = JobState.RUNNING
        stage_run.status = JobState.RUNNING
        stage_run.attempt += 1
        self._jobs.save(job)

        try:
            self._execute_stage(job, stage_run, message)
        except Exception as exc:
            stage_run.status = JobState.FAILED
            stage_run.error_code = type(exc).__name__
            job.state = JobState.FAILED
            self._jobs.save(job)
            _log_event(message, "stage_failed", error_code=type(exc).__name__)
            raise

    def _execute_stage(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if message.stage == StageName.VALIDATE:
            validation = run_validate_stage(
                message,
                storage=self._storage,
                media=self._media,
                source_bucket=self._source_bucket,
                min_duration_ms=self._min_duration_ms,
                max_duration_ms=self._max_duration_ms,
                max_dimension=self._max_dimension,
            )
            if not validation.is_valid:
                raise ValueError("Media validation failed")
            self._enqueue_normalize(job, validation.object_key)
            stage_run.status = JobState.SUCCEEDED
            stage_run.cache_key = validation.cache_key
            stage_run.output_key = validation.object_key
            self._jobs.save(job)
            _log_event(
                message,
                "stage_succeeded",
                duration_ms=validation.duration_ms,
                cache_key=validation.cache_key,
            )
            return

        if message.stage == StageName.NORMALIZE:
            normalization = run_normalize_stage(
                message,
                storage=self._storage,
                media=self._media,
                source_bucket=self._source_bucket,
                working_bucket=self._working_bucket,
                target_fps=self._target_fps,
            )
            stage_run.status = JobState.SUCCEEDED
            stage_run.output_key = normalization.working_copy_key
            job.state = JobState.SUCCEEDED
            self._jobs.save(job)
            _log_event(
                message,
                "stage_succeeded",
                working_copy_key=normalization.working_copy_key,
            )
            return

        raise NotImplementedError(f"Unsupported stage: {message.stage.value}")

    def _enqueue_normalize(self, job: Job, object_key: str) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=StageName.NORMALIZE,
                idempotency_key=f"{job.id}:normalize",
                payload={"object_key": object_key},
            )
        )

    @staticmethod
    def _get_or_create_stage(stages: list[StageRun], stage: StageName) -> StageRun:
        for existing in stages:
            if existing.stage == stage:
                return existing
        created = StageRun(stage=stage)
        stages.append(created)
        return created
