"""OpenTelemetry stage spans, W3C trace propagation, and worker metrics."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from packages.adapters.observability.correlation import with_request_id
from packages.adapters.observability.instruments import counter, histogram, telemetry_safe

MESSAGING_SYSTEM = "azure_storage_queue"


def current_trace_fields() -> dict[str, str]:
    """Return active OTel trace_id and span_id as hex strings when recording."""
    try:
        from opentelemetry import trace
    except ImportError:
        return {}
    span = trace.get_current_span()
    ctx = span.get_span_context() if span is not None else None
    if ctx is None or not ctx.is_valid:
        return {}
    return {
        "trace_id": f"{ctx.trace_id:032x}",
        "span_id": f"{ctx.span_id:016x}",
    }


def inject_trace_context() -> dict[str, str]:
    """Inject active W3C traceparent/tracestate into a plain dict carrier."""
    try:
        from opentelemetry import propagate
    except ImportError:
        return {}
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier


def with_trace_context(payload: dict[str, Any], *, queue: str) -> dict[str, Any]:
    """Return a copy of the queue payload with the trace carrier under `_trace`.

    The bound request id goes under `_request_id` (ADR-0021), whether or not tracing is on.

    The carrier is injected inside a short PRODUCER span, so the worker's CONSUMER span becomes its
    child. Tempo's service graph draws an edge only for a producer/consumer (or client/server) span
    pair, so this is what shows `comixlab-api -> comixlab-worker-*` in Grafana. Never raises.
    """
    try:
        from opentelemetry import trace
        from opentelemetry.trace import SpanKind

        with trace.get_tracer("comixlab.queue").start_as_current_span(
            f"comixlab.queue.enqueue.{queue}",
            kind=SpanKind.PRODUCER,
            attributes={**_messaging_attrs(queue), "messaging.operation": "publish"},
        ):
            carrier = inject_trace_context()
    except Exception:
        carrier = {}
    enriched = with_request_id(payload)
    return {**enriched, "_trace": carrier} if carrier else enriched


def _stage_attrs(
    stage: str, workspace_id: str, project_id: str, job_id: str, attempt: int
) -> dict[str, str | int]:
    return {
        **_messaging_attrs(stage),
        "messaging.operation": "process",
        "comixlab.stage": stage,
        "comixlab.workspace_id": workspace_id,
        "comixlab.project_id": project_id,
        "comixlab.job_id": job_id,
        "comixlab.attempt": attempt,
    }


def _messaging_attrs(queue: str) -> dict[str, str]:
    return {"messaging.system": MESSAGING_SYSTEM, "messaging.destination.name": queue}


def _extract_parent_context(carrier: dict[str, str] | None) -> Any:
    if not carrier:
        return None
    try:
        from opentelemetry import propagate
    except ImportError:
        return None
    return propagate.extract(carrier)


@contextmanager
def stage_span(
    stage: str,
    *,
    workspace_id: str,
    project_id: str,
    job_id: str,
    attempt: int,
    carrier: dict[str, str] | None = None,
) -> Iterator[Any]:
    """Run a worker stage inside an OTel CONSUMER span linked to upstream trace context."""
    try:
        from opentelemetry import trace
        from opentelemetry.trace import SpanKind, Status, StatusCode
    except ImportError:
        yield None
        return

    tracer = trace.get_tracer("comixlab.worker")
    parent_ctx = _extract_parent_context(carrier)
    attrs = _stage_attrs(stage, workspace_id, project_id, job_id, attempt)
    with tracer.start_as_current_span(
        f"comixlab.stage.{stage}",
        context=parent_ctx,
        kind=SpanKind.CONSUMER,
        attributes=attrs,
        record_exception=False,  # exception text can embed transcripts or SQL parameters
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_attribute("exception.type", type(exc).__name__)
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise


@telemetry_safe
def record_stage_metric(
    *,
    stage: str,
    outcome: str,
    duration_ms: float,
    error_code: str = "",
) -> None:
    """Record stage run count and latency histogram via OpenTelemetry Metrics."""
    runs = counter(
        "comixlab.stage.runs",
        "Total pipeline stage executions by stage, outcome, and error code.",
    )
    latency = histogram(
        "comixlab.stage.duration_ms", "Pipeline stage execution duration in milliseconds."
    )
    if runs is not None:
        runs.add(1, attributes={"stage": stage, "outcome": outcome, "error_code": error_code})
    if latency is not None:
        latency.record(duration_ms, attributes={"stage": stage, "outcome": outcome})


@telemetry_safe
def record_drain_metric(*, worker_pool: str, processed: int) -> None:
    """Record messages processed per worker drain invocation."""
    drained = counter(
        "comixlab.worker.drain.messages", "Total queue messages processed by worker pool."
    )
    if drained is not None:
        drained.add(processed, attributes={"worker_pool": worker_pool})


@telemetry_safe
def capture_stage_exception(
    exc: Exception,
    *,
    stage: str,
    job_id: str,
    workspace_id: str,
    attempt: int,
) -> None:
    """Forward unexpected worker exceptions to Sentry with stage context when enabled."""
    try:
        import sentry_sdk
    except ImportError:
        return
    if not sentry_sdk.is_initialized():
        return
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("comixlab.stage", stage)
        scope.set_tag("comixlab.workspace_id", workspace_id)
        scope.set_extra("job_id", job_id)
        scope.set_extra("attempt", attempt)
        sentry_sdk.capture_exception(exc)
