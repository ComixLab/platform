"""CLI entrypoint for ComixLab event-driven Container Apps Job workers."""

from __future__ import annotations

import json
import logging
from typing import Literal

from apps.worker.config import WorkerSettings
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.core.domain import StageName
from packages.core.errors import PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    QueueConsumerPort,
    StoragePort,
    TranscriptionPort,
    WorkflowPort,
)

logger = logging.getLogger("comixlab.worker")


def _log_json(event: str, **extra: object) -> None:
    """Emit structured JSON log line."""
    logger.info(json.dumps({"event": event, **extra}))


def _stages_for_pool(pool: Literal["media", "ai", "all"]) -> tuple[StageName, ...]:
    """Return ordered stage queues drained by the given worker pool."""
    if pool == "media":
        return (StageName.VALIDATE, StageName.NORMALIZE)
    if pool == "ai":
        return (StageName.TRANSCRIBE,)
    return (StageName.VALIDATE, StageName.NORMALIZE, StageName.TRANSCRIBE)


def drain_media_queues(
    *,
    runner: StageRunner,
    consumer: QueueConsumerPort,
    stages: tuple[StageName, ...] = (StageName.VALIDATE, StageName.NORMALIZE),
    max_messages: int = 10,
    visibility_timeout: int = 300,
    max_dequeue_count: int = 3,
) -> int:
    """Poll each stage queue up to max_messages total and process messages."""
    processed = 0
    for stage in stages:
        remaining = max_messages - processed
        if remaining <= 0:
            break
        messages = consumer.receive_messages(
            stage,
            max_messages=remaining,
            visibility_timeout=visibility_timeout,
        )
        for queued in messages:
            try:
                runner.handle(queued.message)
            except (PermanentStageError, LookupError) as exc:
                logger.error(
                    json.dumps(
                        {
                            "event": "queue_message_permanent_failure",
                            "stage": stage.value,
                            "job_id": queued.message.job_id,
                            "error_code": type(exc).__name__,
                        }
                    )
                )
                consumer.delete_message(stage, queued.receipt)
                processed += 1
                continue
            except Exception as exc:
                if queued.dequeue_count >= max_dequeue_count:
                    logger.error(
                        json.dumps(
                            {
                                "event": "queue_message_max_retries_exceeded",
                                "stage": stage.value,
                                "job_id": queued.message.job_id,
                                "error_code": type(exc).__name__,
                            }
                        )
                    )
                    consumer.delete_message(stage, queued.receipt)
                    processed += 1
                else:
                    logger.error(
                        json.dumps(
                            {
                                "event": "queue_message_retryable_failure",
                                "stage": stage.value,
                                "job_id": queued.message.job_id,
                                "error_code": type(exc).__name__,
                            }
                        )
                    )
                continue
            consumer.delete_message(stage, queued.receipt)
            processed += 1
    return processed


def _build_jobs(cfg: WorkerSettings) -> JobRepositoryPort:
    """Construct job repository adapter from worker settings."""
    if cfg.repository_backend == "postgres":
        from sqlalchemy.orm import sessionmaker

        from packages.adapters.postgres import PostgresJobRepository, create_db_engine

        engine = create_db_engine(cfg.database_url.get_secret_value())
        session_factory = sessionmaker(bind=engine)
        return PostgresJobRepository(session_factory)
    return InMemoryJobRepository()


def _build_storage(cfg: WorkerSettings) -> StoragePort:
    """Construct object storage adapter from worker settings."""
    if cfg.storage_backend == "r2":
        from packages.adapters.r2 import CloudflareR2StorageAdapter

        return CloudflareR2StorageAdapter(
            endpoint_url=cfg.storage_r2_endpoint_url,
            access_key_id=cfg.storage_r2_access_key_id.get_secret_value(),
            secret_access_key=cfg.storage_r2_secret_access_key.get_secret_value(),
        )
    return InMemoryStorageAdapter()


def _build_workflow(cfg: WorkerSettings) -> tuple[WorkflowPort, QueueConsumerPort]:
    """Construct workflow queue adapter from worker settings."""
    if cfg.workflow_backend == "azure_queue":
        from packages.adapters.azure_queue import AzureStorageQueueWorkflowAdapter

        adapter = AzureStorageQueueWorkflowAdapter(account_url=cfg.workflow_azure_queue_account_url)
        return adapter, adapter
    in_memory = InMemoryWorkflowAdapter()
    return in_memory, in_memory


def _build_transcriber(cfg: WorkerSettings) -> TranscriptionPort:
    """Construct ASR transcription adapter from worker settings."""
    if cfg.asr_backend == "stub":
        from packages.adapters.faster_whisper.adapter import StubTranscriptionAdapter

        return StubTranscriptionAdapter()

    from packages.adapters.faster_whisper.adapter import FasterWhisperAdapter

    return FasterWhisperAdapter(
        model_name=cfg.asr_model,
        device=cfg.asr_device,
        compute_type=cfg.asr_compute_type,
        timeout_s=cfg.asr_timeout_s,
    )


def main() -> None:
    """Drain queued stages for the configured worker pool and exit."""
    cfg = WorkerSettings()
    logging.basicConfig(
        level=getattr(logging, cfg.obs_log_level.upper(), logging.INFO),
        format="%(message)s",
    )
    jobs = _build_jobs(cfg)
    storage = _build_storage(cfg)
    workflow, consumer = _build_workflow(cfg)
    media = FFmpegMediaAdapter(
        probe_timeout_s=cfg.media_probe_timeout_s,
        normalize_timeout_s=cfg.media_normalize_timeout_s,
    )
    transcriber = _build_transcriber(cfg)
    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        transcriber=transcriber,
        source_bucket=cfg.media_source_bucket,
        working_bucket=cfg.media_working_bucket,
        story_bucket=cfg.media_story_bucket,
        asr_language=cfg.asr_language or None,
        min_duration_ms=cfg.media_min_duration_ms,
        max_duration_ms=cfg.media_max_duration_ms,
        max_dimension=cfg.media_max_dimension,
        target_fps=cfg.media_target_fps,
    )
    _log_json("worker_drain_started", env=cfg.env, worker_pool=cfg.worker_pool)
    processed = drain_media_queues(
        runner=runner,
        consumer=consumer,
        stages=_stages_for_pool(cfg.worker_pool),
        max_messages=cfg.worker_max_messages_per_run,
        visibility_timeout=cfg.worker_visibility_timeout_seconds,
        max_dequeue_count=cfg.worker_max_dequeue_count,
    )
    _log_json("worker_drain_completed", env=cfg.env, processed=processed)


if __name__ == "__main__":
    main()
