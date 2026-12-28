"""Export structured log events over OTLP so Grafana shows logs next to their traces.

Application logs go through structlog (JSON to stdout, collected by Azure Log Analytics). This
module additionally forwards each event to the OpenTelemetry Logs API. The record is emitted in the
active trace context, so Grafana links a log line to its trace by `trace_id` automatically.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import MutableMapping
from typing import Any

from packages.adapters.observability.instruments import telemetry_safe

# structlog level name -> (OTel severity number, OTel severity text).
_SEVERITY = {
    "debug": (5, "DEBUG"),
    "info": (9, "INFO"),
    "warning": (13, "WARN"),
    "warn": (13, "WARN"),
    "error": (17, "ERROR"),
    "exception": (17, "ERROR"),
    "critical": (21, "FATAL"),
}
# Only first-party loggers are exported: third-party libraries (azure, urllib3, botocore, ...) log
# request URLs and headers, and the exporter's own HTTP calls would otherwise feed back into it.
_FIRST_PARTY = ("comixlab", "packages")
# Keys that are the record itself, not attributes.
_RESERVED = {"event", "level", "timestamp"}


def install_logging(resource: Any, url: str, headers: dict[str, str] | None) -> None:
    """Install a global OTLP LoggerProvider that batches records to `url`."""
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.logs import set_logger_provider
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor

    provider = LoggerProvider(resource=resource)
    provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=url, headers=headers))
    )
    set_logger_provider(provider)
    root = logging.getLogger()
    if not any(isinstance(h, StdlibJsonLogHandler) for h in root.handlers):
        root.addHandler(StdlibJsonLogHandler())


def _attributes(event_dict: MutableMapping[str, Any]) -> dict[str, str | int | float | bool]:
    attrs: dict[str, str | int | float | bool] = {}
    for key, value in event_dict.items():
        if key in _RESERVED or value is None:
            continue
        attrs[key] = value if isinstance(value, str | int | float | bool) else str(value)
    return attrs


# Re-entry guard: a failing export is itself logged (e.g. `telemetry_call_failed`), and that log
# line would re-enter `_emit` and recurse without bound.
_state = threading.local()


def _emit(event_dict: MutableMapping[str, Any]) -> None:
    if getattr(_state, "emitting", False):
        return
    _state.emitting = True
    try:
        _emit_record(event_dict)
    finally:
        _state.emitting = False


@telemetry_safe  # inside the guard: its failure warning must not re-enter `_emit`
def _emit_record(event_dict: MutableMapping[str, Any]) -> None:
    from opentelemetry.logs import LogRecord, SeverityNumber, get_logger

    number, text = _SEVERITY.get(str(event_dict.get("level", "info")).lower(), (9, "INFO"))
    get_logger("comixlab").emit(
        LogRecord(
            severity_number=SeverityNumber(number),
            severity_text=text,
            body=str(event_dict.get("event", "")),
            attributes=_attributes(event_dict),
        )
    )


def otel_log_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: forward the event to OTLP (a no-op until a provider is installed)."""
    _emit(event_dict)
    return event_dict


class StdlibJsonLogHandler(logging.Handler):
    """Export stdlib log records; workers log `json.dumps({...})` lines through `logging`.

    A JSON-object message becomes the record's event plus attributes (same shape as structlog
    events); any other message is exported as the body. OTel's own loggers are skipped so a
    failing exporter cannot feed its own error logs back into the pipeline.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if not _is_first_party(record.name) or _export_in_progress():
                return
            _emit(_event_from(record))
        except Exception:  # a log call must never raise into application code
            self.handleError(record)


def _is_first_party(name: str) -> bool:
    return any(name == prefix or name.startswith(prefix + ".") for prefix in _FIRST_PARTY)


def _export_in_progress() -> bool:
    """True while the SDK exports a batch (it sets this context key around the HTTP call)."""
    from opentelemetry.context import _SUPPRESS_INSTRUMENTATION_KEY, get_value

    return bool(get_value(_SUPPRESS_INSTRUMENTATION_KEY))


def _event_from(record: logging.LogRecord) -> dict[str, Any]:
    message = record.getMessage()
    event: dict[str, Any] = {"event": message, "logger": record.name}
    if message.startswith("{"):
        try:
            parsed = json.loads(message)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict) and "event" in parsed:
            event = parsed
    event["level"] = record.levelname.lower()
    return event
