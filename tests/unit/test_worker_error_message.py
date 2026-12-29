"""Permanent-failure log messages are bounded, single-line and attached only to our own errors."""

from __future__ import annotations

from apps.worker.events import MAX_ERROR_MESSAGE_CHARS, permanent_error_message
from packages.core.errors import PermanentStageError


def test_message_is_single_line_and_bounded() -> None:
    exc = PermanentStageError("Missing stylized panel asset:\n  'a/b/panels/j/p.jpg'")
    assert permanent_error_message(exc) == "Missing stylized panel asset: 'a/b/panels/j/p.jpg'"

    long = PermanentStageError("x" * (MAX_ERROR_MESSAGE_CHARS * 3))
    assert len(permanent_error_message(long)) == MAX_ERROR_MESSAGE_CHARS
