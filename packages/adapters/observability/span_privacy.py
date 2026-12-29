"""Strip exception text and URL query strings from spans before they leave the process.

Instrumentation libraries record ``str(exc)``, tracebacks and full URLs on their own, so this is
enforced once at the exporter rather than at each instrumentation site.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import Status

from packages.adapters.observability.redaction import REDACTED

_URL_KEYS = frozenset({"http.url", "http.target", "url.full"})
_QUERY_KEY = "url.query"
# Allow-list: anything else on an `exception` event may embed the message.
_SAFE_EXCEPTION_KEYS = frozenset({"exception.type", "exception.escaped"})
# The leading `ExceptionType` of an SDK status description such as `ValueError: <message>`.
_TYPE_PREFIX = re.compile(r"^([A-Za-z_][\w.]*)(?::|$)")


def _safe_attribute(key: str, value: Any) -> Any:
    if key == _QUERY_KEY:
        return REDACTED
    if key in _URL_KEYS:
        base, separator, _ = str(value).partition("?")
        return f"{base}?{REDACTED}" if separator else value
    return value


def _safe_event(event: Event) -> Event:
    attributes: Mapping[str, Any] = event.attributes or {}
    if event.name == "exception":
        attributes = {k: v for k, v in attributes.items() if k in _SAFE_EXCEPTION_KEYS}
    return Event(event.name, attributes, event.timestamp)


def _safe_status(status: Status) -> Status:
    if not status.description:
        return status
    match = _TYPE_PREFIX.match(status.description)
    return Status(status.status_code, match.group(1) if match else REDACTED)


def redact_span(span: ReadableSpan) -> ReadableSpan:
    """Return a copy of ``span`` that is safe to export."""
    attributes = {k: _safe_attribute(k, v) for k, v in (span.attributes or {}).items()}
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        events=[_safe_event(event) for event in span.events],
        links=span.links,
        kind=span.kind,
        status=_safe_status(span.status),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class RedactingSpanExporter(SpanExporter):
    """Wrap a span exporter so it only ever receives redacted spans."""

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([redact_span(span) for span in spans])

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)

    def shutdown(self) -> None:
        self._inner.shutdown()
