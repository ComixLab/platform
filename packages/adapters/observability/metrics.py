"""OpenTelemetry stage spans, W3C trace propagation, and worker metrics."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from packages.adapters.observability.instruments import counter, histogram, telemetry_safe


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


def with_trace_context(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the queue payload plus the active W3C trace carrier under `_trace` (if any).

    Lets the consumer continue the producer's trace, so API request and worker stages link.
    """
    carrier = inject_trace_context()
    return {**payload, "_trace": carrier} if carrier else dict(payload)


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
    attrs: dict[str, str | int] = {
        "comixlab.stage": stage,
        "comixlab.workspace_id": workspace_id,
        "comixlab.project_id": project_id,
        "comixlab.job_id": job_id,
        "comixlab.attempt": attempt,
    }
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
