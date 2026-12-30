"""Last-resort scrubbing of log events: secrets, presigned URLs and exception messages.

A safety net, not a licence: callers must still pass only safe values.
"""

from __future__ import annotations

import os
import re
import sys
import traceback
from collections.abc import MutableMapping
from typing import Any

REDACTED = "[redacted]"
# The lookaheads keep harmless names readable (`input_tokens`, `token_count`, `tokenizer`,
# `total_token_usage`, `cookie_consent`); any other use of these words is masked.
_SENSITIVE_KEY = re.compile(
    r"authorization|cookie(?![_-]?consent)|token(?!s|izer|[_-]?(?:count|usage|limit))"
    r"|secret|password|passwd|api[_-]?key",
    re.IGNORECASE,
)
# An ordinary (possibly hyphenated) word after "basic"/"bearer" is prose, not a credential, but only
# if the word really ends there: `secret.A8f9` or `abcdefgh%2F...` is one dotted or encoded token.
_PROSE_WORD = (
    r"(?-i:(?![A-Z]?[a-z]+(?:-[a-z]+)*"
    r"[.;,:!?)\]}\"']*(?:\s|$)))"  # punctuation, then a space or the end
)
_SCRUBBERS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Any URL query string: S3/R2 and Azure SAS signatures live there.
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^\s?\"'<>]+)\?[^\s\"'<>]+"), rf"\1?{REDACTED}"),
    # Signature parameters of relative or already-split URLs.
    (re.compile(r"(?i)([?&](?:x-amz-[a-z-]+|sig|signature|token)=)[^&\s\"']+"), rf"\1{REDACTED}"),
    # A signature parameter quoted without its URL.
    (
        re.compile(r"(?i)\b(x-amz-(?:signature|credential|security-token)=)[^&\s\"']+"),
        rf"\1{REDACTED}",
    ),
    # Userinfo runs to the last "@" before the path: a password may itself contain "@".
    (re.compile(r"://[^/\s:@\"']*:[^/\s\"']+@"), f"://{REDACTED}@"),
    # After "authorization" anything is a credential, however much it looks like a word.
    (
        re.compile(
            r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?(?:bearer|basic)(?:\s+|%20))[^\s\"',]+"
        ),
        rf"\1{REDACTED}",
    ),
    (
        re.compile(rf"(?i)\b(bearer|basic)(\s+|%20){_PROSE_WORD}[\w.~+/=-]{{8,}}"),
        rf"\1 {REDACTED}",
    ),
    # A raw JWT: base64url JSON header and payload both start with `eyJ`.
    (re.compile(r"eyJ[\w-]{5,}\.eyJ[\w-]+\.[\w-]*"), REDACTED),
)
MAX_STACK_FRAMES = 20


def _scrub_text(text: str) -> str:
    for pattern, replacement in _SCRUBBERS:
        text = pattern.sub(replacement, text)
    return text


def _scrub(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, dict):
        return _scrub_mapping(value)
    if isinstance(value, list | tuple | set | frozenset):
        return [_scrub(item) for item in value]
    if isinstance(value, BaseException):
        return type(value).__name__  # messages can embed user text or SQL parameters
    return _scrub_text(str(value))


def _scrub_mapping(mapping: MutableMapping[Any, Any]) -> dict[str, Any]:
    return {
        str(key): REDACTED if _SENSITIVE_KEY.search(str(key)) else _scrub(value)
        for key, value in mapping.items()
    }


def redact_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: mask sensitive keys and scrub every string, at any depth."""
    return _scrub_mapping(event_dict)


def frame_label(frame: traceback.FrameSummary) -> str:
    """``file:line in function``: a code location, never source text or locals."""
    return f"{os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}"


def _resolve_exception(exc_info: Any) -> BaseException | None:
    if isinstance(exc_info, BaseException):
        return exc_info
    if isinstance(exc_info, tuple):
        return exc_info[1] if len(exc_info) > 1 else None
    return sys.exc_info()[1] if exc_info else None


def _cause_types(exc: BaseException) -> list[str]:
    seen = {id(exc)}
    names: list[str] = []
    current = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        names.append(type(current).__name__)
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return names


def safe_exception_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: replace ``exc_info`` with exception types and code locations only."""
    event_dict.pop("stack_info", None)
    exc = _resolve_exception(event_dict.pop("exc_info", None))
    if exc is None:
        return event_dict
    frames = traceback.extract_tb(exc.__traceback__)[-MAX_STACK_FRAMES:]
    event_dict["error_type"] = type(exc).__name__
    event_dict["stack"] = [frame_label(frame) for frame in frames]
    if causes := _cause_types(exc):
        event_dict["caused_by"] = causes
    return event_dict
