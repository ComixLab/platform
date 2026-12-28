"""Structured log events are exported over OTLP with their trace context; service names per pool."""

from __future__ import annotations

import pytest

from apps.worker.config import WorkerSettings
from packages.adapters.observability import otel_logs


def _local_provider(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    from opentelemetry import logs
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    monkeypatch.setattr(logs, "get_logger", lambda *_a, **_k: provider.get_logger("t"))
    return exporter


def test_log_event_is_exported_with_trace_context_and_attributes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentelemetry.sdk.trace import TracerProvider

    exporter = _local_provider(monkeypatch)
    tracer = TracerProvider().get_tracer("t")
    with tracer.start_as_current_span("work") as span:
        event = {"event": "stage_done", "level": "warning", "job_id": "job_1", "n": 2, "x": None}
        out = otel_logs.otel_log_processor(None, "warning", event)
        trace_id = span.get_span_context().trace_id
    assert out is event  # the processor never alters the event
    (record,) = exporter.get_finished_logs()
    log = record.log_record
    assert log.body == "stage_done"
    assert log.severity_text == "WARN"
    assert dict(log.attributes or {}) == {"job_id": "job_1", "n": 2}
    assert log.trace_id == trace_id


def test_unserialisable_values_become_strings_and_failures_never_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exporter = _local_provider(monkeypatch)
    otel_logs.otel_log_processor(None, "info", {"event": "e", "obj": object, "level": "info"})
    (record,) = exporter.get_finished_logs()
    assert isinstance((record.log_record.attributes or {})["obj"], str)

    from opentelemetry import logs

    monkeypatch.setattr(logs, "get_logger", lambda *_a, **_k: (_ for _ in ()).throw(OSError("x")))
    otel_logs.otel_log_processor(None, "info", {"event": "e"})  # must not raise


def test_worker_service_name_defaults_to_the_pool_and_can_be_overridden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COMIXLAB_OBS_SERVICE_NAME", raising=False)
    assert WorkerSettings(worker_pool="ai").obs_service_name == "comixlab-worker-ai"
    assert WorkerSettings(worker_pool="media").obs_service_name == "comixlab-worker-media"
    assert WorkerSettings(worker_pool="ai", obs_service_name="custom").obs_service_name == "custom"


def test_flush_also_flushes_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    from opentelemetry import logs

    from packages.adapters.observability import flush_observability

    flushed: list[str] = []

    class _Logs:
        def force_flush(self, _timeout: int) -> None:
            flushed.append("logs")

    monkeypatch.setattr(logs, "get_logger_provider", lambda: _Logs())
    flush_observability()
    assert "logs" in flushed


def test_stdlib_json_lines_are_exported_as_event_and_attributes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import logging

    exporter = _local_provider(monkeypatch)
    logger = logging.getLogger("comixlab.worker.test")
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(otel_logs.StdlibJsonLogHandler())
    logger.warning(json.dumps({"event": "queue_ack_failed", "stage": "s1", "job_id": "job_1"}))
    logger.info("plain text line")
    logging.getLogger("opentelemetry.exporter.test").addHandler(otel_logs.StdlibJsonLogHandler())
    logging.getLogger("opentelemetry.exporter.test").error("export failed")  # skipped: no loop
    first, second = (r.log_record for r in exporter.get_finished_logs())
    assert first.body == "queue_ack_failed"
    assert first.severity_text == "WARN"
    assert dict(first.attributes or {}) == {"stage": "s1", "job_id": "job_1"}
    assert second.body == "plain text line"


def test_a_failing_logs_install_does_not_disable_traces_and_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from packages.adapters import observability

    def _boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("logs down")

    monkeypatch.setattr(observability, "install_logging", _boom)
    monkeypatch.setattr(observability, "_install_tracing", lambda *_a: None)
    monkeypatch.setattr(observability, "_install_metrics", lambda *_a: None)
    assert observability.configure_otel(
        service_name="svc", environment="test", otlp_endpoint="http://localhost:4318"
    )


def test_failing_provider_does_not_recurse_through_its_own_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    from opentelemetry import logs

    def _down(*_a: object, **_k: object) -> None:
        raise OSError("down")

    monkeypatch.setattr(logs, "get_logger", _down)
    root = logging.getLogger()
    handler = otel_logs.StdlibJsonLogHandler()
    root.addHandler(handler)
    try:
        logging.getLogger("comixlab.worker").warning('{"event": "x"}')  # must not RecursionError
    finally:
        root.removeHandler(handler)
