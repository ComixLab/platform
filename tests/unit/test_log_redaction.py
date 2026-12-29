"""Redaction safety net, one-line tracebacks and uvicorn lines through the shared pipeline."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterator
from typing import Any

import pytest
import structlog

from packages.adapters.observability import configure_logging

PRESIGNED = "https://acct.r2.cloudflarestorage.com/bucket/a.mp4?X-Amz-Signature=deadbeef"


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    hook = sys.excepthook
    yield
    structlog.contextvars.clear_contextvars()
    configure_logging(level="INFO", json_logs=True)
    sys.excepthook = hook


def _setup(capsys: Any) -> None:
    configure_logging(level="INFO", json_logs=True, service="comixlab-test")
    capsys.readouterr()


def _only_line(capsys: Any) -> tuple[str, dict[str, Any]]:
    (line,) = capsys.readouterr().out.splitlines()
    return line, json.loads(line)


def test_sensitive_fields_and_presigned_urls_are_masked_at_any_depth(capsys: Any) -> None:
    _setup(capsys)
    structlog.get_logger("comixlab.api").info(
        "upload",
        authorization="Bearer abcdefgh12345678",
        headers={"Set-Cookie": "session=s3cr3t", "X-Api-Key": "k-123"},
        client_secret="s3cr3t",
        refresh_token="s3cr3t",
        db_password="s3cr3t",
        input_tokens=42,
        urls={PRESIGNED},
        url=PRESIGNED,
        note=f"retrying {PRESIGNED} with Bearer abcdefgh12345678",
        dsn="postgresql://user:hunter2@db/comixlab",
        error=ValueError("transcript: hello"),
    )
    line, payload = _only_line(capsys)
    for leaked in ("abcdefgh", "s3cr3t", "k-123", "deadbeef", "hunter2", "transcript"):
        assert leaked not in line
    assert payload["input_tokens"] == 42
    assert payload["url"].endswith("/bucket/a.mp4?[redacted]")
    assert payload["error"] == "ValueError"


def _raise_chained() -> None:
    try:
        raise KeyError(PRESIGNED)
    except KeyError as exc:
        raise RuntimeError("transcript: hello") from exc


@pytest.mark.parametrize("name", ["comixlab.api", "uvicorn.error"])
def test_tracebacks_are_one_json_line_without_messages(capsys: Any, name: str) -> None:
    _setup(capsys)
    try:
        _raise_chained()
    except RuntimeError as exc:
        if name.startswith("comixlab"):
            structlog.get_logger(name).exception("boom")
        else:
            logging.getLogger(name).error("Exception in ASGI application\n", exc_info=exc)
    line, payload = _only_line(capsys)
    assert payload["level"] == "error" and payload["error_type"] == "RuntimeError"
    assert payload["caused_by"] == ["KeyError"]
    assert any("_raise_chained" in frame for frame in payload["stack"])
    assert "transcript" not in line and "deadbeef" not in line


def test_stdlib_messages_lose_exception_text(capsys: Any) -> None:
    _setup(capsys)
    library = logging.getLogger("some.library")
    library.error("failed: %s", ValueError("transcript: hello"))
    library.error("Traceback (most recent call last):\n ValueError: transcript: hello")
    library.error("failed: %(err)s", {"err": ValueError("transcript: hello")})
    first, second, named = (json.loads(row) for row in capsys.readouterr().out.splitlines())
    assert first["event"] == named["event"] == "failed: ValueError"
    assert second["event"] == "traceback_omitted"


def test_uvicorn_startup_lines_use_the_shared_pipeline(capsys: Any) -> None:
    plain = logging.StreamHandler()
    logging.getLogger("uvicorn").addHandler(plain)
    logging.getLogger("uvicorn").propagate = False
    _setup(capsys)
    logging.getLogger("uvicorn.error").info("Started server process [%d]", 7)
    _, payload = _only_line(capsys)
    assert payload["event"] == "Started server process [7]"
    assert payload["service"] == "comixlab-test"


def test_uncaught_exceptions_are_logged_as_json(capsys: Any) -> None:
    _setup(capsys)
    try:
        _raise_chained()
    except RuntimeError as exc:
        sys.excepthook(type(exc), exc, exc.__traceback__)
    line, payload = _only_line(capsys)
    assert payload["event"] == "unhandled_exception" and payload["level"] == "critical"
    assert "transcript" not in line
