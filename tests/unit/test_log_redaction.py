"""Redaction safety net, one-line tracebacks and uvicorn lines through the shared pipeline."""

from __future__ import annotations

import base64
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


def _segment(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


# A made-up, unsigned token, assembled here so that no token-shaped literal sits in the repo.
SYNTHETIC_JWT = ".".join(map(_segment, ('{"alg":"none"}', '{"sub":"test"}', "not-a-signature")))


def test_harmless_names_and_prose_are_not_masked(capsys: Any) -> None:
    _setup(capsys)
    harmless: dict[str, Any] = {
        "token_count": 12,
        "tokenizer": "whisper",
        "total_token_usage": 34,
        "cookie_consent": True,
        "note": "basic validation failed; bearer token-based login",
    }
    structlog.get_logger("comixlab.api").info("usage", **harmless)
    _, payload = _only_line(capsys)
    assert {key: payload[key] for key in harmless} == harmless


@pytest.mark.parametrize(
    "text",
    [
        f"jwt {SYNTHETIC_JWT} rejected",
        "bad X-Amz-Signature=5ec7e7 in request",
        "dsn postgresql://user:pa@5ec7e7@db:5432/comixlab",
        "dsn redis://:5ec7e7@cache:6379",
        "header Authorization: Bearer secretword",
        "sent Basic dXNlcjpwYXNz",
    ],
)
def test_bare_credentials_in_text_are_masked(capsys: Any, text: str) -> None:
    _setup(capsys)
    structlog.get_logger("comixlab.api").info("failed", note=text)
    _, payload = _only_line(capsys)
    signature = SYNTHETIC_JWT.rsplit(".", 1)[1]
    for leaked in ("eyJ", signature, "5ec7e7", "secretword", "dXNlcjpwYXNz"):
        assert leaked not in payload["note"]
    assert "[redacted]" in payload["note"]


# Joined at runtime so that no credential-shaped literal sits in the repo.
@pytest.mark.parametrize(
    ("separator", "parts"),
    [
        (".", ("secret", "A8f93kLm29xQ")),
        (".", ("live", "9f8e7d6c5b4a3210")),
        ("%2F", ("abcdefgh", "A8f93kLm")),
        (":", ("abcdefgh", "A8f93kLm")),
        (".", ("secret", "morewords")),
    ],
)
@pytest.mark.parametrize("scheme", ["Bearer", "Basic"])
def test_tokens_that_start_like_a_word_are_masked(
    capsys: Any, scheme: str, separator: str, parts: tuple[str, str]
) -> None:
    _setup(capsys)
    structlog.get_logger("comixlab.api").info(
        "failed", note=f"sent {scheme} {separator.join(parts)} upstream"
    )
    _, payload = _only_line(capsys)
    assert parts[0] not in payload["note"] and "[redacted]" in payload["note"]


@pytest.mark.parametrize(
    "text",
    [
        "basic validation failed",
        "bearer token-based login",
        "(basic validation).",
        'he said "basic validation", then left',
        "unsupported: basic authentication",
    ],
)
def test_prose_after_basic_or_bearer_stays_readable(capsys: Any, text: str) -> None:
    _setup(capsys)
    structlog.get_logger("comixlab.api").info("failed", note=text)
    _, payload = _only_line(capsys)
    assert payload["note"] == text
