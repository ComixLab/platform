"""Export structured log events over OTLP so Grafana shows logs next to their traces.

Application logs go through one pipeline (``logging_setup``: JSON to stdout, collected by Azure
Log Analytics). This module additionally forwards each event to the OpenTelemetry Logs API. The
record is emitted in the active trace context, so Grafana links a log line to its trace by
`trace_id` automatically.
"""

from __future__ import annotations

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
_FIRST_PARTY = ("comixlab", "packages", "apps")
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


def _export_in_progress() -> bool:
    """True while the SDK exports a batch (it sets this context key around the HTTP call)."""
    from opentelemetry.context import _SUPPRESS_INSTRUMENTATION_KEY, get_value

    return bool(get_value(_SUPPRESS_INSTRUMENTATION_KEY))


def exportable(logger_name: str) -> bool:
    """Whether a stdlib record may go over OTLP: first-party and not emitted by the exporter."""
    first_party = any(
        logger_name == prefix or logger_name.startswith(prefix + ".") for prefix in _FIRST_PARTY
    )
    return first_party and not _export_in_progress()
