"""Queue backlog, wait-time, delivery, job-outcome and export-failure metrics."""

from __future__ import annotations

from packages.adapters.observability.instruments import counter, gauge, histogram, telemetry_safe

# Delivery outcomes recorded per stage queue (a bounded set keeps metric cardinality low).
QUEUE_EVENTS = (
    "retry_scheduled",
    "permanent_failure",
    "retries_exhausted",
    "failure_not_recorded",
)


@telemetry_safe
def record_queue_depth(*, queue: str, depth: int) -> None:
    """Set the approximate backlog (messages waiting) of one stage queue."""
    instrument = gauge("comixlab.queue.depth", "Approximate messages waiting per stage queue.")
    if instrument is not None:
        instrument.set(depth, attributes={"queue": queue})


@telemetry_safe
def record_queue_wait(*, stage: str, wait_ms: float) -> None:
    """Record how long a message sat in its queue before a worker started it."""
    instrument = histogram(
        "comixlab.queue.wait_ms", "Time a stage message waited in its queue before processing."
    )
    if instrument is not None:
        instrument.record(max(wait_ms, 0.0), attributes={"stage": stage})


@telemetry_safe
def record_queue_event(*, stage: str, event: str) -> None:
    """Count a queue delivery outcome (retry, permanent failure, retries exhausted, ...)."""
    instrument = counter(
        "comixlab.queue.events", "Queue message delivery outcomes by stage and event."
    )
    if instrument is not None:
        instrument.add(1, attributes={"stage": stage, "event": event})


@telemetry_safe
def record_job_outcome(*, state: str, final_stage: str) -> None:
    """Count a job reaching a terminal state (succeeded or failed) and the stage it ended on."""
    instrument = counter("comixlab.job.outcomes", "Jobs reaching a terminal state.")
    if instrument is not None:
        instrument.add(1, attributes={"state": state, "final_stage": final_stage})


@telemetry_safe
def record_export_failure(*, error_code: str) -> None:
    """Count an on-demand export that failed for good; these bypass the stage and job metrics."""
    instrument = counter("comixlab.export.failures", "On-demand exports that failed permanently.")
    if instrument is not None:
        instrument.add(1, attributes={"error_code": error_code})
