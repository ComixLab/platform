"""Log levels, correlation ids, one JSON schema and exception locations stay safe and consistent."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.api.middleware.request_log import request_log_level
from apps.worker.events import exception_location, log_event
from packages.adapters.observability import configure_logging, emit_json
from packages.core.domain import StageMessage, StageName

HTTP_OK = 200
HTTP_NOT_FOUND = 404
HTTP_CONFLICT = 409
HTTP_UNAVAILABLE = 503
JOB_ROUTE = "/v1/jobs/{job_id}"
EXPORT_ROUTE = "/v1/jobs/{job_id}/exports/{export_id}"


@pytest.mark.parametrize(
    ("method", "route", "status", "expected"),
    [
        ("GET", "/healthz", HTTP_OK, "debug"),
        ("GET", "/readyz", HTTP_OK, "debug"),
        ("GET", JOB_ROUTE, HTTP_OK, "debug"),
        ("GET", EXPORT_ROUTE, HTTP_OK, "debug"),
        ("GET", EXPORT_ROUTE, HTTP_CONFLICT, "warning"),
        ("GET", JOB_ROUTE, HTTP_NOT_FOUND, "warning"),
        ("GET", "/readyz", HTTP_UNAVAILABLE, "error"),
        ("POST", "/v1/projects", 201, "info"),
        ("DELETE", JOB_ROUTE, HTTP_OK, "info"),
        ("GET", None, 401, "warning"),
    ],
)
def test_request_log_level(method: str, route: str | None, status: int, expected: str) -> None:
    assert request_log_level(method, route, status) == expected


def _client() -> TestClient:
    container = build_container(Settings(env="test", auth_cf_access_enabled=False))
    return TestClient(create_app(container))


def _http_events(capsys: Any) -> list[dict[str, Any]]:
    return _http_events_from(capsys.readouterr().out)


def _http_events_from(out: str) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    return [row for row in rows if row.get("event") == "http_request_completed"]


def test_polling_and_probes_are_quiet_at_info_but_failures_are_logged(capsys: Any) -> None:
    client = _client()
    capsys.readouterr()
    client.get("/healthz")
    client.get("/readyz")
    assert _http_events(capsys) == []
    client.get("/v1/jobs/job_nope", headers={"X-Workspace-Id": "ws_alpha"})
    (event,) = _http_events(capsys)
    assert event["level"] == "warning"
    assert event["job_id"] == "job_nope"
    assert event["workspace_id"] == "ws_alpha"
    assert event["route"] == JOB_ROUTE


def test_request_log_never_contains_authorization(capsys: Any) -> None:
    client = _client()
    capsys.readouterr()
    client.get(
        "/v1/jobs/job_nope",
        headers={"X-Workspace-Id": "ws_alpha", "Authorization": "Bearer super-secret-token"},
    )
    out = capsys.readouterr().out
    assert len(_http_events_from(out)) == 1
    assert "super-secret-token" not in out


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_every_service_stamps_the_same_schema(capsys: Any) -> None:
    configure_logging(level="INFO", json_logs=True, service="comixlab-test")
    import structlog

    structlog.get_logger("t").info("api_event")
    api_line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    logger = logging.getLogger("comixlab.worker")
    collect = _Collect()
    logger.addHandler(collect)
    try:
        emit_json(logger, logging.WARNING, "worker_event", job_id="job_1", skipped=None)
    finally:
        logger.removeHandler(collect)
    worker_line = json.loads(collect.records[-1].getMessage())
    shared = {"event", "level", "timestamp", "service"}
    assert shared <= api_line.keys() and shared <= worker_line.keys()
    assert api_line["service"] == worker_line["service"] == "comixlab-test"
    assert worker_line["level"] == "warning" and "skipped" not in worker_line
    configure_logging(level="INFO", json_logs=True)


def test_log_event_honours_level_and_carries_correlation_ids() -> None:
    message = StageMessage(
        job_id="job_a",
        workspace_id="ws_a",
        project_id="prj_a",
        stage=StageName.VALIDATE,
        idempotency_key="idem_a",
    )
    collect = _Collect()
    logger = logging.getLogger("comixlab.worker")
    previous_level = logger.level
    logger.addHandler(collect)
    logger.setLevel(logging.INFO)
    try:
        log_event(message, "stage_failed", level=logging.ERROR, error_code="Boom")
    finally:
        logger.removeHandler(collect)
        logger.setLevel(previous_level)
    record = collect.records[-1]
    payload = json.loads(record.getMessage())
    assert record.levelno == logging.ERROR and payload["level"] == "error"
    assert (payload["workspace_id"], payload["project_id"], payload["job_id"]) == (
        "ws_a",
        "prj_a",
        "job_a",
    )
    assert payload["stage"] == StageName.VALIDATE.value


def _raise_with_secret() -> None:
    raise ValueError("password=hunter2 transcript: hello")


def test_exception_location_names_the_frame_but_not_the_message() -> None:
    try:
        _raise_with_secret()
    except ValueError as exc:
        location = exception_location(exc)
    assert location is not None
    assert "_raise_with_secret" in location and "test_logging_hardening.py:" in location
    assert "hunter2" not in location and "transcript" not in location
    assert exception_location(ValueError("never raised")) is None


def test_preflight_is_logged_once_with_request_id(capsys: Any) -> None:
    container = build_container(
        Settings(env="test", auth_cf_access_enabled=False, api_cors_origins="https://app.example")
    )
    client = TestClient(create_app(container))
    capsys.readouterr()
    resp = client.options(
        "/v1/jobs/job_1",
        headers={"Origin": "https://app.example", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers["X-Request-Id"]
    (event,) = _http_events(capsys)
    assert event["status_code"] == resp.status_code
