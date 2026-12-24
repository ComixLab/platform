from __future__ import annotations

import json

import structlog
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from packages.adapters.observability import (
    configure_logging,
    configure_otel,
    configure_sentry,
    parse_otlp_headers,
)


def test_parse_otlp_headers_handles_valid_and_malformed_entries() -> None:
    parsed = parse_otlp_headers("Authorization=Basic abc123, , invalid_entry, X-Scope=dev")
    assert parsed == {"Authorization": "Basic abc123", "X-Scope": "dev"}
    assert parse_otlp_headers("") == {}


def test_sentry_and_otel_are_safe_noops_when_unconfigured() -> None:
    assert configure_sentry(dsn="", environment="test") is False
    assert (
        configure_otel(
            service_name="comixlab-api",
            environment="test",
            otlp_endpoint="",
        )
        is False
    )
    

def test_configure_logging_emits_json_with_request_id(capsys: object) -> None:
    configure_logging(level="INFO", json_logs=True)
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id="req_test123")
    structlog.get_logger("test").info("obs_smoke", stage="unit")
    structlog.contextvars.clear_contextvars()

    captured = capsys.readouterr()  # type: ignore[attr-defined]
    payload = json.loads(captured.out.strip().splitlines()[-1])
    assert payload["event"] == "obs_smoke"
    assert payload["request_id"] == "req_test123"
    assert payload["stage"] == "unit"


def test_request_id_middleware_generates_and_echoes_header() -> None:
    app = create_app(build_container(Settings(env="test", auth_cf_access_enabled=False)))
    client = TestClient(app)

    generated = client.get("/healthz")
    assert generated.status_code == 200
    assert generated.headers["X-Request-Id"].startswith("req_")

    preserved = client.get("/healthz", headers={"X-Request-Id": "req_custom_42"})
    assert preserved.status_code == 200
    assert preserved.headers["X-Request-Id"] == "req_custom_42"
