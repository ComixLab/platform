from __future__ import annotations

import json
import time
from typing import Any

import pytest
import structlog
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.worker import main as worker_main
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.observability import (
    _otlp_signal_endpoint,
    configure_logging,
    configure_otel,
    configure_sentry,
    current_trace_fields,
    flush_observability,
    inject_trace_context,
    parse_otlp_headers,
    record_drain_metric,
    record_stage_metric,
    stage_span,
)
from packages.adapters.panel_stylizer import StubPanelStylizer
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.errors import PermanentStageError, PersistenceError


def test_parse_otlp_headers_and_signal_endpoints() -> None:
    parsed = parse_otlp_headers("Authorization=Basic abc123, , invalid_entry, X-Scope=dev")
    assert parsed == {"Authorization": "Basic abc123", "X-Scope": "dev"}
    assert parse_otlp_headers("") == {}


def test_parse_otlp_headers_percent_decodes_values() -> None:
    """Grafana Cloud rejects a literal `Basic%20<token>`; the OTel spec requires decoding."""
    parsed = parse_otlp_headers("%41uthorization=Basic%20abc%3D%3D%20")
    assert parsed == {"Authorization": "Basic abc=="}
    base = "https://otlp-gateway.example.com/otlp"
    assert _otlp_signal_endpoint(base, "traces") == f"{base}/v1/traces"
    assert _otlp_signal_endpoint(f"{base}/v1/traces", "metrics") == f"{base}/v1/metrics"


def test_sentry_otel_and_flush_are_safe_noops_when_unconfigured() -> None:
    assert configure_sentry(dsn="", environment="test") is False
    assert (
        configure_otel(service_name="comixlab-api", environment="test", otlp_endpoint="") is False
    )
    flush_observability(timeout_millis=100)


def test_configure_logging_emits_json_with_request_id(capsys: Any) -> None:
    configure_logging(level="INFO", json_logs=True)
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req_test123")
    structlog.get_logger("test").info("obs_smoke", stage="unit")
    structlog.contextvars.clear_contextvars()

    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["event"] == "obs_smoke"
    assert payload["request_id"] == "req_test123"
    assert payload["stage"] == "unit"


def test_request_id_middleware_echoes_header_and_logs_status_code(capsys: Any) -> None:
    app = create_app(build_container(Settings(env="test", auth_cf_access_enabled=False)))
    client = TestClient(app)

    generated = client.get("/healthz")
    assert generated.status_code == 200
    assert generated.headers["X-Request-Id"].startswith("req_")
    capsys.readouterr()
    missing = client.get("/v1/jobs/job_missing", headers={"X-Workspace-Id": "ws_alpha"})
    assert missing.status_code == 404
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines() if line]
    http_events = [row for row in lines if row.get("event") == "http_request_completed"]
    assert http_events and http_events[-1]["status_code"] == 404
    assert http_events[-1]["workspace_id"] == "ws_alpha"
    assert http_events[-1]["job_id"] == "job_missing"
    assert http_events[-1]["level"] == "warning"

    preserved = client.get("/healthz", headers={"X-Request-Id": "req_custom_42"})
    assert preserved.status_code == 200
    assert preserved.headers["X-Request-Id"] == "req_custom_42"


def test_readyz_verifies_db_ping_and_returns_503_on_failure() -> None:
    container = build_container(Settings(env="test", auth_cf_access_enabled=False))
    pinged: list[bool] = []
    container.db_ping = lambda: pinged.append(True)
    client = TestClient(create_app(container))
    ok = client.get("/readyz")
    assert ok.status_code == 200 and ok.json() == {"status": "ready", "env": "test"}
    assert pinged == [True]

    def _broken_db() -> None:
        raise PersistenceError("connection refused")

    container.db_ping = _broken_db
    down = client.get("/readyz")
    assert down.status_code == 503
    assert down.json()["detail"] == "database unavailable"


def test_stage_span_propagates_w3c_trace_context_and_records_metrics() -> None:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider

    trace.set_tracer_provider(TracerProvider())
    with stage_span(
        "comixlab.ai.plan-pages",
        workspace_id="ws_1",
        project_id="prj_1",
        job_id="job_1",
        attempt=1,
    ):
        parent_fields = current_trace_fields()
        carrier = inject_trace_context()
    assert len(parent_fields.get("trace_id", "")) == 32
    assert "traceparent" in carrier

    with stage_span(
        "comixlab.media.stylize",
        workspace_id="ws_1",
        project_id="prj_1",
        job_id="job_1",
        attempt=1,
        carrier=carrier,
    ):
        child_fields = current_trace_fields()
    assert child_fields["trace_id"] == parent_fields["trace_id"]
    record_stage_metric(stage="comixlab.media.stylize", outcome="succeeded", duration_ms=12.5)
    record_drain_metric(worker_pool="media", processed=1)


def test_stage_runner_records_started_and_completed_timestamps() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    job = Job(
        id="job_ts",
        workspace_id="ws_1",
        project_id="prj_1",
        idempotency_key="idem-ts",
        state=JobState.QUEUED,
        stages=[StageRun(StageName.STYLIZE)],
    )
    jobs.create(job)
    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=FFmpegMediaAdapter(),
        stylizer=StubPanelStylizer(),
    )
    msg = StageMessage("job_ts", "ws_1", "prj_1", StageName.STYLIZE, "job_ts:stylize", {})
    with pytest.raises(PermanentStageError):
        runner.handle(msg, final_attempt=True)
    saved = jobs.get(workspace_id="ws_1", job_id="job_ts")
    assert saved is not None
    stage = saved.stages[0]
    assert stage.started_at is not None and stage.completed_at is not None
    assert stage.completed_at >= stage.started_at


def test_worker_main_flushes_observability_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    flushed: list[bool] = []
    monkeypatch.setattr(worker_main, "_configure_worker_observability", lambda _cfg: None)
    monkeypatch.setattr(worker_main, "build_runner", lambda _cfg: (None, None))
    monkeypatch.setattr(
        worker_main,
        "drain_media_queues",
        lambda **_kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    monkeypatch.setattr(worker_main, "flush_observability", lambda: flushed.append(True))
    with pytest.raises(RuntimeError, match="boom"):
        worker_main.main()
    assert flushed == [True]


def test_retry_after_failed_attempt_resets_completed_at(monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = InMemoryJobRepository()
    job = Job(
        id="job_retry",
        workspace_id="ws_1",
        project_id="prj_1",
        idempotency_key="idem-retry",
        state=JobState.QUEUED,
        stages=[StageRun(StageName.STYLIZE)],
    )
    jobs.create(job)
    runner = StageRunner(
        jobs=jobs,
        workflow=InMemoryWorkflowAdapter(),
        storage=InMemoryStorageAdapter(),
        media=FFmpegMediaAdapter(),
        stylizer=StubPanelStylizer(),
    )
    calls: list[int] = []

    def flaky(_job: Job, stage_run: StageRun, _message: StageMessage) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("transient")
        stage_run.status = JobState.SUCCEEDED

    monkeypatch.setattr(runner._handlers, "execute", flaky)
    msg = StageMessage("job_retry", "ws_1", "prj_1", StageName.STYLIZE, "job_retry:stylize", {})
    with pytest.raises(RuntimeError):
        runner.handle(msg, final_attempt=False)
    failed = jobs.get(workspace_id="ws_1", job_id="job_retry")
    assert failed is not None
    failed_end = failed.stages[0].completed_at
    assert failed_end is not None
    time.sleep(0.002)
    runner.handle(msg, final_attempt=False)
    done = jobs.get(workspace_id="ws_1", job_id="job_retry")
    assert done is not None
    stage = done.stages[0]
    assert stage.attempt == 2
    assert stage.completed_at is not None and stage.completed_at > failed_end
