"""API enqueue sites attach the active W3C trace so worker stages join the request trace."""

from __future__ import annotations

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.job_starter import create_initial_job
from packages.adapters.observability import current_trace_fields, with_trace_context


def _enqueued_payload() -> dict[str, object]:
    container = build_container(Settings(env="test"))
    create_initial_job(
        container,
        workspace_id="ws_1",
        project_id="prj_1",
        idempotency_key="idem-1",
        payload={"object_key": "k"},
    )
    return container.workflow.enqueued[0].payload  # type: ignore[attr-defined,no-any-return]


def test_job_start_payload_carries_the_active_trace() -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    tracer = TracerProvider().get_tracer("test")
    with tracer.start_as_current_span("POST /uploads/complete"):
        trace_id = current_trace_fields()["trace_id"]
        payload = _enqueued_payload()
    carrier = payload["_trace"]
    assert isinstance(carrier, dict)
    assert trace_id in carrier["traceparent"]
    assert payload["object_key"] == "k"
    assert trace.get_current_span().get_span_context().is_valid is False


def test_payload_is_copied_unchanged_without_an_active_trace() -> None:
    payload = {"a": "b"}
    result = with_trace_context(payload)
    assert result == payload
    assert result is not payload
