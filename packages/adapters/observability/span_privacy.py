"""Strip exception text and URL query strings from spans before they leave the process.

Instrumentation libraries record ``str(exc)``, tracebacks and full URLs on their own, so this is
enforced once at the exporter rather than at each instrumentation site.
"""

from __future__ import annotations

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


def _exception_types(span: ReadableSpan) -> set[str]:
    """Short names of the exception types recorded on ``span``, as attribute or event."""
    sources = [span.attributes, *(event.attributes for event in span.events)]
    return {
        str(source["exception.type"]).rsplit(".", 1)[-1]
        for source in sources
        if source and "exception.type" in source
    }


def _safe_status(span: ReadableSpan) -> Status:
    """Reduce the description (``Type: <message>``) to a type the span also recorded.

    Looking like an identifier is not enough: a message can be a single word.
    """
    status = span.status
    if not status.description:
        return status
    prefix = status.description.split(":", 1)[0]
    safe = prefix if prefix in _exception_types(span) else REDACTED
    return Status(status.status_code, safe)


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
        status=_safe_status(span),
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
