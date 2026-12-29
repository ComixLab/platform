"""Bounded queue drain loop with ack, backoff, and max-dequeue handling."""

from __future__ import annotations

import logging

from apps.worker.events import permanent_error_message
from apps.worker.runner import StageRunner
from apps.worker.stages.export_request import is_on_demand_export
from packages.adapters.observability import (
    bound_request_id,
    emit_json,
    record_queue_depth,
    record_queue_event,
    record_queue_wait,
)
from packages.core.domain import QueuedStageMessage, StageName, utc_now
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import QueueConsumerPort

logger = logging.getLogger("comixlab.worker")


def _log_permanent_failure(stage: StageName, queued: QueuedStageMessage, exc: Exception) -> None:
    """Log an acked permanent failure, with the message only for errors the worker authors."""
    extra = (
        {"error_message": permanent_error_message(exc)}
        if isinstance(exc, PermanentStageError)
        else {}
    )
    # stage_failed (runner) already logged the failure at error level; this records the ack.
    level = logging.WARNING if isinstance(exc, PermanentStageError) else logging.ERROR
    _log_queue_event(
        "queue_message_permanent_failure",
        stage,
        queued,
        level=level,
        error_code=type(exc).__name__,
        **extra,
    )


def _log_queue_event(
    event: str,
    stage: StageName,
    queued: QueuedStageMessage,
    *,
    level: int = logging.ERROR,
    **extra: str | None,
) -> None:
    message = queued.message
    emit_json(
        logger,
        level,
        event,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        job_id=message.job_id,
        stage=stage.value,
        dequeue_count=queued.dequeue_count,
        **extra,
    )


def _ack(consumer: QueueConsumerPort, stage: StageName, queued: QueuedStageMessage) -> None:
    """Delete a message; a stale receipt only means it will be redelivered."""
    try:
        consumer.delete_message(stage, queued.receipt)
    except Exception as exc:
        _log_queue_event(
            "queue_ack_failed",
            stage,
            queued,
            level=logging.WARNING,
            error_code=type(exc).__name__,
        )


def _delay(
    consumer: QueueConsumerPort, stage: StageName, queued: QueuedStageMessage, seconds: int
) -> None:
    try:
        consumer.set_retry_delay(stage, queued.receipt, seconds)
    except Exception as exc:
        _log_queue_event(
            "queue_delay_failed",
            stage,
            queued,
            level=logging.WARNING,
            error_code=type(exc).__name__,
        )


def _fail_exhausted(
    runner: StageRunner,
    consumer: QueueConsumerPort,
    stage: StageName,
    queued: QueuedStageMessage,
    retry_delay_seconds: int,
) -> None:
    """Earlier attempts were killed (OOM/timeout) before they could report failure."""
    try:
        runner.fail_job(queued.message, error_code="MaxDequeueExceeded")
    except Exception as exc:
        record_queue_event(stage=stage.value, event="failure_not_recorded")
        _log_queue_event("queue_failure_not_recorded", stage, queued, error_code=type(exc).__name__)
        _delay(consumer, stage, queued, retry_delay_seconds)
        return
    record_queue_event(stage=stage.value, event="retries_exhausted")
    _log_queue_event("queue_message_max_retries_exceeded", stage, queued)
    _ack(consumer, stage, queued)


def _schedule_retry(
    consumer: QueueConsumerPort,
    stage: StageName,
    queued: QueuedStageMessage,
    exc: Exception,
    retry_delay_seconds: int,
) -> None:
    record_queue_event(stage=stage.value, event="retry_scheduled")
    # The runner's stage_failed warning already holds the error location, except for on-demand
    # exports (they bypass it), where this is the only failure signal and must stay a warning.
    _log_queue_event(
        "queue_message_retryable_failure",
        stage,
        queued,
        level=logging.WARNING if is_on_demand_export(queued.message) else logging.INFO,
        error_code=type(exc).__name__,
    )
    _delay(consumer, stage, queued, retry_delay_seconds)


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
        _fail_exhausted(runner, consumer, stage, queued, retry_delay_seconds)
        return
    final_attempt = queued.dequeue_count >= max_dequeue_count
    _record_wait(stage, queued)
    try:
        runner.handle(queued.message, final_attempt=final_attempt)
    except (PermanentStageError, JobNotFoundError) as exc:
        record_queue_event(stage=stage.value, event="permanent_failure")
        _log_permanent_failure(stage, queued, exc)
    except FailureNotRecordedError as exc:
        record_queue_event(stage=stage.value, event="failure_not_recorded")
        _log_queue_event("queue_failure_not_recorded", stage, queued, error_code=str(exc))
        _delay(consumer, stage, queued, retry_delay_seconds)
        return
    except Exception as exc:
        if not final_attempt:
            _schedule_retry(consumer, stage, queued, exc, retry_delay_seconds)
            return
        record_queue_event(stage=stage.value, event="retries_exhausted")
        # stage_failed (runner) carries the error location; this records giving up on the message.
        _log_queue_event(
            "queue_message_max_retries_exceeded", stage, queued, error_code=type(exc).__name__
        )
    _ack(consumer, stage, queued)


def _record_wait(stage: StageName, queued: QueuedStageMessage) -> None:
    if queued.enqueued_at is not None and queued.dequeue_count == 1:
        wait_ms = (utc_now() - queued.enqueued_at).total_seconds() * 1000
        record_queue_wait(stage=stage.value, wait_ms=wait_ms)


def _report_depths(consumer: QueueConsumerPort, stages: tuple[StageName, ...]) -> None:
    """Gauge each polled queue's backlog; telemetry must never break the drain."""
    for stage in stages:
        try:
            record_queue_depth(queue=stage.value, depth=consumer.approximate_depth(stage))
        except Exception as exc:
            emit_json(
                logger,
                logging.WARNING,
                "queue_depth_failed",
                stage=stage.value,
                error_code=type(exc).__name__,
            )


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
    _report_depths(consumer, stages)
    for stage in stages:
        while processed < max_messages:
            batch = consumer.receive_messages(
                stage, max_messages=1, visibility_timeout=visibility_timeout
            )
            if not batch:
                break
            with bound_request_id(batch[0].message.payload):
                _process_one(
                    runner=runner,
                    consumer=consumer,
                    stage=stage,
                    queued=batch[0],
                    max_dequeue_count=max_dequeue_count,
                    retry_delay_seconds=retry_delay_seconds,
                )
            processed += 1
    _report_depths(consumer, stages)
    return processed
