"""Bounded queue drain loop with ack, backoff, and max-dequeue handling."""

from __future__ import annotations

import json
import logging

from apps.worker.runner import StageRunner
from packages.core.domain import QueuedStageMessage, StageName
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import QueueConsumerPort

logger = logging.getLogger("comixlab.worker")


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
        _log_queue_event("queue_failure_not_recorded", stage, queued, error_code=type(exc).__name__)
        _delay(consumer, stage, queued, retry_delay_seconds)
        return
    _log_queue_event("queue_message_max_retries_exceeded", stage, queued)
    _ack(consumer, stage, queued)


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
