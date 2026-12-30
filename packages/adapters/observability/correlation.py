"""The API request id, carried through queue payloads so worker logs can be joined to it."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

import structlog

# Ids come from clients and queue messages: accept only a bounded safe charset.
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
# Optional key of a queue payload; messages without it (queued earlier) stay valid (ADR-0021).
REQUEST_ID_PAYLOAD_KEY = "_request_id"


def _valid(value: Any) -> bool:
    return isinstance(value, str) and REQUEST_ID_PATTERN.fullmatch(value) is not None


def with_request_id(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the payload carrying the request id bound to the log context, if any."""
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    return {**payload, REQUEST_ID_PAYLOAD_KEY: request_id} if _valid(request_id) else dict(payload)


@contextmanager
def bound_request_id(payload: Mapping[str, Any]) -> Iterator[None]:
    """Stamp the payload's request id on every log line (and follow-on message) of this block."""
    request_id = payload.get(REQUEST_ID_PAYLOAD_KEY)
    fields = {"request_id": request_id} if _valid(request_id) else {}
    with structlog.contextvars.bound_contextvars(**fields):
        yield
