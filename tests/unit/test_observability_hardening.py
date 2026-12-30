"""Sentry data minimization, bounded DB waits and latency histogram boundaries."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from packages.adapters.observability import configure_sentry, instruments
from packages.adapters.postgres import engine as engine_module


def test_sentry_never_sends_frame_locals_or_user_info(monkeypatch: pytest.MonkeyPatch) -> None:
    import sentry_sdk

    captured: dict[str, Any] = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))
    assert configure_sentry(dsn="https://k@o1.ingest.sentry.io/1", environment="dev") is True
    assert captured["data_collection"]["stack_frame_variables"] is False
    assert captured["data_collection"]["user_info"] is False


def test_postgres_engine_bounds_connect_and_socket_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        engine_module, "create_engine", lambda url, **kwargs: seen.update(url=url, **kwargs)
    )
    engine_module.create_db_engine("postgresql://u:p@db.example/app")
    args = seen["connect_args"]
    assert seen["url"].startswith("postgresql+psycopg://")
    assert seen["pool_pre_ping"] is True and seen["pool_timeout"] > 0
    assert args["connect_timeout"] == engine_module.PG_CONNECT_TIMEOUT_S
    assert args["keepalives"] == 1 and args["tcp_user_timeout"] > 0


def test_sqlite_engine_gets_no_postgres_connect_args(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        engine_module, "create_engine", lambda url, **kwargs: seen.update(url=url, **kwargs)
    )
    engine_module.create_db_engine("sqlite:///:memory:")
    assert "connect_args" not in seen


def test_ping_caps_statement_time_on_postgres() -> None:
    executed: list[str] = []

    class _Conn:
        class dialect:  # noqa: N801 - mimics SQLAlchemy's attribute shape
            name = "postgresql"

        def __enter__(self) -> _Conn:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, statement: Any) -> None:
            executed.append(str(statement))

    class _Engine:
        def connect(self) -> _Conn:
            return _Conn()

    engine_module.ping_db(_Engine())  # type: ignore[arg-type]
    assert "set_config" in executed[0]
    assert len(executed) == 2  # the timeout cap, then the probe


def test_latency_histograms_cover_long_stage_durations(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = InMemoryMetricReader()
    meter = MeterProvider(metric_readers=[reader], views=instruments.latency_views()).get_meter("t")
    monkeypatch.setattr(instruments, "_meter", lambda: meter)
    instruments.histogram.cache_clear()
    try:
        histogram = instruments.histogram("comixlab.stage.duration_ms", "d")
        assert histogram is not None
        histogram.record(240_000)  # a 4-minute stage must not land in the +Inf bucket
        data = reader.get_metrics_data()
        assert data is not None
        point = data.resource_metrics[0].scope_metrics[0].metrics[0].data.data_points[0]
        assert max(point.explicit_bounds) >= 900_000
        assert sum(point.bucket_counts[:-1]) == 1 and point.bucket_counts[-1] == 0
    finally:
        instruments.histogram.cache_clear()


def test_sentry_events_lose_exception_messages_but_keep_types() -> None:
    from packages.adapters.observability.sentry_setup import _scrub_sentry_event

    event = {
        "message": "SECRET TRANSCRIPT",
        "exception": {"values": [{"type": "ValueError", "value": "SECRET TRANSCRIPT"}]},
    }
    scrubbed = _scrub_sentry_event(event, None)
    assert "message" not in scrubbed
    assert scrubbed["exception"]["values"][0]["type"] == "ValueError"
    assert "SECRET" not in str(scrubbed)


def test_bad_sentry_dsn_does_not_stop_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    import sentry_sdk

    def _boom(**_: Any) -> None:
        raise ValueError("BadDsn")

    monkeypatch.setattr(sentry_sdk, "init", _boom)
    assert configure_sentry(dsn="not-a-dsn", environment="dev") is False


def test_stage_span_records_exception_type_but_not_message(monkeypatch: pytest.MonkeyPatch) -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from packages.adapters.observability import stage_span

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", lambda *_a, **_k: provider.get_tracer("t"))
    with (
        pytest.raises(ValueError),
        stage_span(
            "comixlab.ai.transcribe", workspace_id="w", project_id="p", job_id="j", attempt=1
        ),
    ):
        raise ValueError("SECRET TRANSCRIPT")
    span = exporter.get_finished_spans()[0]
    assert span.attributes is not None and span.attributes["exception.type"] == "ValueError"
    assert not span.events  # no recorded exception event carrying the message
    from packages.adapters.observability.span_privacy import redact_span

    assert redact_span(span).status.description == "ValueError"  # the type survives export


def test_record_functions_never_raise_when_the_instrument_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from packages.adapters.observability import record_queue_event, record_stage_metric

    class _Broken:
        def add(self, *_: object, **__: object) -> None:
            raise RuntimeError("exporter down")

        record = add

    monkeypatch.setattr(
        instruments,
        "_meter",
        lambda: type(
            "M",
            (),
            {
                "create_counter": lambda *_a, **_k: _Broken(),
                "create_histogram": lambda *_a, **_k: _Broken(),
            },
        )(),
    )
    for factory in (instruments.counter, instruments.histogram):
        factory.cache_clear()
    try:
        record_stage_metric(stage="s", outcome="failed", duration_ms=1.0, error_code="X")
        record_queue_event(stage="s", event="retry_scheduled")  # must not raise
    finally:
        for factory in (instruments.counter, instruments.histogram):
            factory.cache_clear()


def test_flush_attempts_metrics_even_when_trace_flush_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry import metrics, trace

    from packages.adapters.observability import flush_observability

    flushed: list[str] = []

    class _Tracer:
        def force_flush(self, _timeout: int) -> None:
            raise RuntimeError("trace exporter down")

    class _Meter:
        def force_flush(self, _timeout: int) -> None:
            flushed.append("metrics")

    monkeypatch.setattr(trace, "get_tracer_provider", lambda: _Tracer())
    monkeypatch.setattr(metrics, "get_meter_provider", lambda: _Meter())
    flush_observability()
    assert flushed == ["metrics"]
