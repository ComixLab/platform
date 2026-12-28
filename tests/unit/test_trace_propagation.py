"""API enqueue sites attach the active W3C trace so worker stages join the request trace."""

from __future__ import annotations

import pytest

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


def test_payload_is_copied_unchanged_without_an_active_trace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry import trace

    monkeypatch.setattr(trace, "get_tracer", lambda *_a, **_k: trace.NoOpTracer())
    payload = {"a": "b"}
    result = with_trace_context(payload, queue="q")
    assert result == payload
    assert result is not payload


def test_enqueue_creates_a_producer_span_the_consumer_becomes_a_child_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import SpanKind

    from packages.adapters.observability import stage_span

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", lambda *_a, **_k: provider.get_tracer("t"))
    with provider.get_tracer("t").start_as_current_span("POST /complete", kind=SpanKind.SERVER):
        payload = with_trace_context({"k": "v"}, queue="comixlab.media.normalize")
    with stage_span(
        "comixlab.media.normalize",
        workspace_id="ws",
        project_id="prj",
        job_id="job",
        attempt=1,
        carrier=payload["_trace"],
    ):
        pass
    server, producer, consumer = (
        next(s for s in exporter.get_finished_spans() if s.kind == kind)
        for kind in (SpanKind.SERVER, SpanKind.PRODUCER, SpanKind.CONSUMER)
    )
    assert producer.parent.span_id == server.context.span_id
    assert consumer.parent.span_id == producer.context.span_id  # the edge Tempo draws
    attrs = producer.attributes or {}
    assert attrs["messaging.system"] == (consumer.attributes or {})["messaging.system"]
    assert attrs["messaging.destination.name"] == "comixlab.media.normalize"
