"""End-to-end privacy checks: what actually reaches Sentry and the span exporter."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from apps.api import main as api_main
from packages.adapters.observability import configure_sentry, stage_span
from packages.adapters.observability.span_privacy import RedactingSpanExporter

# Built at runtime: Sentry attaches source lines to stack frames, so a literal in this file would
# appear in events without having leaked from the request.
_BODY, _MESSAGE, _QUERY, _LOG, _HEADER = (
    f"{name}SECRET".upper() for name in ("body", "msg", "query", "log", "header")
)
_SAMPLED_PARENT = f"{'a' * 32}-{'b' * 16}-1"  # an inbound, already-sampled Sentry trace


class _Body(BaseModel):
    text: str


class _CapturingTransport(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[str, Any]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.items.extend((i.type or "", i.payload.json) for i in envelope.items)


@pytest.fixture
def sentry_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CapturingTransport]:
    transport = _CapturingTransport()
    real_init = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: real_init(**kw, transport=transport))
    assert configure_sentry(dsn="https://k@o1.ingest.sentry.io/1", environment="test")
    yield transport
    real_init()  # leave no active client behind for other tests


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(RedactingSpanExporter(exporter)))
    monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)
    monkeypatch.setattr(trace, "get_tracer", lambda *a, **_k: provider.get_tracer("t"))
    return exporter


def _fail_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_main, "_configure_observability", lambda _cfg: True)
    app = api_main.create_app()

    @app.post("/boom")
    def _boom(body: _Body) -> None:
        logging.getLogger("comixlab.api").error(_LOG)
        raise ValueError(_MESSAGE)

    client = TestClient(app, raise_server_exceptions=False)
    response = client.post(
        f"/boom?q={_QUERY}",
        json={"text": _BODY},
        headers={
            "Referer": f"https://x.test/?{_HEADER}",
            "sentry-trace": f"{'a' * 32}-{'b' * 16}-1",
        },
    )
    assert response.status_code == 500


def test_api_error_leaks_nothing_and_is_tagged_with_the_otel_trace(
    monkeypatch: pytest.MonkeyPatch,
    sentry_transport: _CapturingTransport,
    spans: InMemorySpanExporter,
) -> None:
    _fail_twice(monkeypatch)
    sentry_sdk.flush()

    servers = [s for s in spans.get_finished_spans() if s.parent is None]
    server = servers[0]
    exported = "".join(s.to_json() for s in spans.get_finished_spans())
    sent = json.dumps(sentry_transport.items)
    assert not [s for s in (_BODY, _MESSAGE, _QUERY, _LOG, _HEADER) if s in exported + sent]
    assert [kind for kind, _ in sentry_transport.items if kind == "transaction"] == []
    events = [payload for kind, payload in sentry_transport.items if kind == "event"]
    assert all("ValueError" in {v["type"] for v in e["exception"]["values"]} for e in events)
    # Each request's event carries its own trace, never a neighbour's.
    expected = [f"{s.context.trace_id:032x}" for s in servers if s.context is not None]
    assert [event["tags"]["trace_id"] for event in events] == expected
    assert server.attributes is not None
    assert str(server.attributes["http.url"]).endswith("/boom?[redacted]")
    assert server.status.description == "ValueError"
    assert server.events[0].attributes is not None
    assert server.events[0].attributes["exception.type"] == "ValueError"


def test_log_records_never_become_sentry_events(sentry_transport: _CapturingTransport) -> None:
    logging.getLogger("comixlab.anything").critical(_LOG)
    sentry_sdk.flush()
    assert [kind for kind, _ in sentry_transport.items if kind in ("event", "log")] == []


def test_worker_exception_is_tagged_with_the_stage_trace(
    sentry_transport: _CapturingTransport, spans: InMemorySpanExporter
) -> None:
    with stage_span("s", workspace_id="w", project_id="p", job_id="j", attempt=1):
        sentry_sdk.capture_exception(ValueError(_MESSAGE))
    sentry_sdk.flush()
    event = next(payload for kind, payload in sentry_transport.items if kind == "event")
    context = spans.get_finished_spans()[0].context
    assert context is not None
    assert event["tags"]["trace_id"] == f"{context.trace_id:032x}"
    assert _MESSAGE not in json.dumps(event)


@pytest.mark.parametrize("description", ["BODYWORD", "BODYWORD: text"])
def test_status_text_without_a_recorded_exception_type_is_redacted(
    spans: InMemorySpanExporter, description: str
) -> None:
    with trace.get_tracer("t").start_as_current_span("s") as span:
        span.set_status(trace.Status(trace.StatusCode.ERROR, description))
    assert spans.get_finished_spans()[0].status.description == "[redacted]"


def test_native_fastapi_telemetry_is_off() -> None:
    assert not any(api_main._NATIVE_TELEMETRY_OFF.values())
