"""CLI entrypoint for ComixLab event-driven Container Apps Job workers."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal

from apps.worker.config import WorkerSettings
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryProjectRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.core.domain import QueuedStageMessage, StageName
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    MediaAnalysisPort,
    ProjectRepositoryPort,
    QueueConsumerPort,
    SpeakerDiarizationPort,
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
        return (StageName.VALIDATE, StageName.NORMALIZE, StageName.ANALYZE)
    if pool == "ai":
        return (StageName.TRANSCRIBE, StageName.IDENTIFY_SPEAKERS)
    return (
        StageName.VALIDATE,
        StageName.NORMALIZE,
        StageName.TRANSCRIBE,
        StageName.ANALYZE,
        StageName.IDENTIFY_SPEAKERS,
    )


def _log_queue_event(
    event: str, stage: StageName, queued: QueuedStageMessage, **extra: str
) -> None:
    logger.error(
        json.dumps({"event": event, "stage": stage.value, "job_id": queued.message.job_id, **extra})
    )


def _ack(consumer: QueueConsumerPort, stage: StageName, queued: QueuedStageMessage) -> None:
    """Delete a message; a stale receipt only means it will be redelivered."""
    try:
        consumer.delete_message(stage, queued.receipt)
    except Exception as exc:
        _log_queue_event("queue_ack_failed", stage, queued, error_code=type(exc).__name__)


def _delay(
    consumer: QueueConsumerPort, stage: StageName, queued: QueuedStageMessage, seconds: int
) -> None:
    try:
        consumer.set_retry_delay(stage, queued.receipt, seconds)
    except Exception as exc:
        _log_queue_event("queue_delay_failed", stage, queued, error_code=type(exc).__name__)


def _process_one(
    *,
    runner: StageRunner,
    consumer: QueueConsumerPort,
    stage: StageName,
    queued: QueuedStageMessage,
    max_dequeue_count: int,
    retry_delay_seconds: int,
) -> None:
    """Handle one message: ack on success/permanent failure, back off on transient failure."""
    if queued.dequeue_count > max_dequeue_count:
        # Earlier attempts were killed (OOM/timeout) before they could report failure.
        try:
            runner.fail_job(queued.message, error_code="MaxDequeueExceeded")
        except Exception as exc:
            _log_queue_event(
                "queue_failure_not_recorded", stage, queued, error_code=type(exc).__name__
            )
            _delay(consumer, stage, queued, retry_delay_seconds)
            return
        _log_queue_event("queue_message_max_retries_exceeded", stage, queued)
        _ack(consumer, stage, queued)
        return
    final_attempt = queued.dequeue_count >= max_dequeue_count
    try:
        runner.handle(queued.message, final_attempt=final_attempt)
    except (PermanentStageError, JobNotFoundError) as exc:
        _log_queue_event(
            "queue_message_permanent_failure", stage, queued, error_code=type(exc).__name__
        )
    except FailureNotRecordedError as exc:
        _log_queue_event("queue_failure_not_recorded", stage, queued, error_code=str(exc))
        _delay(consumer, stage, queued, retry_delay_seconds)
        return
    except Exception as exc:
        code = type(exc).__name__
        if not final_attempt:
            _log_queue_event("queue_message_retryable_failure", stage, queued, error_code=code)
            _delay(consumer, stage, queued, retry_delay_seconds)
            return
        _log_queue_event("queue_message_max_retries_exceeded", stage, queued, error_code=code)
    _ack(consumer, stage, queued)


def drain_media_queues(
    *,
    runner: StageRunner,
    consumer: QueueConsumerPort,
    stages: tuple[StageName, ...] = (StageName.VALIDATE, StageName.NORMALIZE, StageName.ANALYZE),
    max_messages: int = 10,
    visibility_timeout: int = 300,
    max_dequeue_count: int = 3,
    retry_delay_seconds: int = 60,
) -> int:
    """Poll stage queues one message at a time, up to max_messages total.

    Messages are received singly so a long stage cannot outlive the visibility
    timeout of messages that are received but not yet started.
    """
    processed = 0
    for stage in stages:
        while processed < max_messages:
            batch = consumer.receive_messages(
                stage, max_messages=1, visibility_timeout=visibility_timeout
            )
            if not batch:
                break
            _process_one(
                runner=runner,
                consumer=consumer,
                stage=stage,
                queued=batch[0],
                max_dequeue_count=max_dequeue_count,
                retry_delay_seconds=retry_delay_seconds,
            )
            processed += 1
    return processed


def _build_repositories(cfg: WorkerSettings) -> tuple[JobRepositoryPort, ProjectRepositoryPort]:
    """Construct job and project repository adapters from worker settings."""
    if cfg.repository_backend == "postgres":
        from sqlalchemy.orm import sessionmaker

        from packages.adapters.postgres import (
            PostgresJobRepository,
            PostgresProjectRepository,
            create_db_engine,
        )

        engine = create_db_engine(cfg.database_url.get_secret_value())
        session_factory = sessionmaker(bind=engine)
        return PostgresJobRepository(session_factory), PostgresProjectRepository(session_factory)
    return InMemoryJobRepository(), InMemoryProjectRepository()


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
        model_id=cfg.asr_model_id or None,
        device=cfg.asr_device,
        compute_type=cfg.asr_compute_type,
        timeout_s=cfg.asr_timeout_s,
    )


def _build_analyzer(cfg: WorkerSettings) -> MediaAnalysisPort:
    """Construct Stage 4 media analysis adapter from worker settings."""
    if cfg.media_analyze_backend == "stub":
        from packages.adapters.opencv_analysis.adapter import StubMediaAnalyzer

        return StubMediaAnalyzer()

    from packages.adapters.opencv_analysis.adapter import OpenCVMediaAnalyzer, build_face_detector

    detector = build_face_detector(
        cfg.face_detector,
        model_path=Path(cfg.face_model_path) if cfg.face_model_path else None,
        model_id=cfg.face_model_id or None,
    )
    return OpenCVMediaAnalyzer(face_detector=detector, timeout_seconds=cfg.media_analyze_timeout_s)


def _build_diarizer(cfg: WorkerSettings) -> SpeakerDiarizationPort:
    """Construct Stage 5 speaker diarization adapter from worker settings."""
    from packages.adapters.speaker_diarization.adapter import build_diarizer

    return build_diarizer(
        cfg.diarizer_backend,
        pause_threshold_ms=cfg.diarizer_pause_threshold_ms,
        max_speakers=cfg.diarizer_max_speakers,
    )


def main() -> None:
    """Drain queued stages for the configured worker pool and exit."""
    cfg = WorkerSettings()
    logging.getLogger("azure").setLevel(logging.WARNING)  # SDK logs full HTTP headers at INFO
    logging.basicConfig(
        level=getattr(logging, cfg.obs_log_level.upper(), logging.INFO),
        format="%(message)s",
    )
    jobs, projects = _build_repositories(cfg)
    storage = _build_storage(cfg)
    workflow, consumer = _build_workflow(cfg)
    media = FFmpegMediaAdapter(
        probe_timeout_s=cfg.media_probe_timeout_s,
        normalize_timeout_s=cfg.media_normalize_timeout_s,
    )
    stages = _stages_for_pool(cfg.worker_pool)
    transcriber = _build_transcriber(cfg) if StageName.TRANSCRIBE in stages else None
    analyzer = _build_analyzer(cfg) if StageName.ANALYZE in stages else None
    diarizer = _build_diarizer(cfg) if StageName.IDENTIFY_SPEAKERS in stages else None
    runner = StageRunner(
        jobs=jobs,
        projects=projects,
        workflow=workflow,
        storage=storage,
        media=media,
        transcriber=transcriber,
        analyzer=analyzer,
        diarizer=diarizer,
        source_bucket=cfg.media_source_bucket,
        working_bucket=cfg.media_working_bucket,
        story_bucket=cfg.media_story_bucket,
        asr_language=cfg.asr_language or None,
        min_duration_ms=cfg.media_min_duration_ms,
        max_duration_ms=cfg.media_max_duration_ms,
        max_dimension=cfg.media_max_dimension,
        target_fps=cfg.media_target_fps,
        media_analyze_max_frames=cfg.media_analyze_max_frames,
    )
    _log_json("worker_drain_started", env=cfg.env, worker_pool=cfg.worker_pool)
    processed = drain_media_queues(
        runner=runner,
        consumer=consumer,
        stages=stages,
        max_messages=cfg.worker_max_messages_per_run,
        visibility_timeout=cfg.worker_visibility_timeout_seconds,
        max_dequeue_count=cfg.worker_max_dequeue_count,
        retry_delay_seconds=cfg.worker_retry_delay_seconds,
    )
    _log_json("worker_drain_completed", env=cfg.env, processed=processed)


if __name__ == "__main__":
    main()
