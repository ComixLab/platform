"""Sentry for exception grouping only: no tracing, no request content, no log capture.

OpenTelemetry owns tracing and logs. Every Sentry event carries the OTel ``trace_id`` as a tag so
an issue can be looked up in Grafana.
"""

from __future__ import annotations

import logging
from typing import Any

from packages.adapters.observability.metrics import current_trace_fields
from packages.adapters.observability.redaction import REDACTED

# Each of these can carry transcripts, scripts, credentials or signed URLs.
_DATA_COLLECTION: dict[str, Any] = {
    "stack_frame_variables": False,
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "database_query_data": False,
    "gen_ai": {"inputs": False, "outputs": False},
}
# Event keys holding free text: captured messages, log records and the trail leading to an error.
_FREE_TEXT_KEYS = ("message", "logentry", "breadcrumbs")
_REQUEST_CONTENT_KEYS = ("data", "query_string", "cookies", "headers", "env")


def _scrub_request(request: dict[str, Any]) -> None:
    for key in _REQUEST_CONTENT_KEYS:
        request.pop(key, None)
    if url := request.get("url"):
        request["url"] = str(url).split("?", 1)[0]


def _scrub_sentry_event(event: Any, _hint: Any) -> Any:
    """Keep exception types and stacks; drop messages and request content; tag the OTel trace."""
    for exc in (event.get("exception") or {}).get("values") or []:
        exc["value"] = REDACTED
    for key in _FREE_TEXT_KEYS:
        event.pop(key, None)
    if request := event.get("request"):
        _scrub_request(request)
    if trace_id := current_trace_fields().get("trace_id"):
        event.setdefault("tags", {})["trace_id"] = trace_id
    return event


def tag_sentry_request(span: Any, _scope: Any) -> None:
    """FastAPI server-span hook: tag the request's Sentry scope with the OTel ``trace_id``.

    Sentry captures API errors outside the server span, where ``before_send`` sees no trace.
    """
    import sentry_sdk

    context = span.get_span_context()
    if context.is_valid:
        sentry_sdk.get_isolation_scope().set_tag("trace_id", f"{context.trace_id:032x}")


def configure_sentry(*, dsn: str, environment: str) -> bool:
    """Initialize Sentry SDK when a DSN is configured; safe no-op otherwise."""
    clean_dsn = dsn.strip()
    if not clean_dsn:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    try:
        sentry_sdk.init(
            dsn=clean_dsn,
            environment=environment,
            # None rather than 0.0: a rate of zero still honours a caller's sampled
            # `sentry-trace` header.
            traces_sample_rate=None,
            # Log lines become neither events, Sentry logs nor breadcrumbs.
            integrations=[LoggingIntegration(level=None, event_level=None, breadcrumb_level=None)],
            max_breadcrumbs=0,
            max_request_body_size="never",
            data_collection=_DATA_COLLECTION,  # type: ignore[arg-type]
            before_send=_scrub_sentry_event,
        )
    except Exception as exc:  # a bad DSN must not stop the API or a worker from starting
        logging.getLogger("comixlab.observability").error(
            "sentry_init_failed: %s", type(exc).__name__
        )
        return False
    return True
