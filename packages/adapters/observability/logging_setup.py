"""The one log pipeline for the API and workers: structlog and stdlib records, JSON on stdout.

structlog events run the pipeline in the calling logger, so the stdlib record already holds the
redacted line (Sentry and other handlers never see raw fields). Records from stdlib loggers
(uvicorn, libraries, adapters) run the same pipeline inside the root formatter.
"""

from __future__ import annotations

import contextlib
import logging
import sys
from collections.abc import MutableMapping
from types import TracebackType
from typing import Any

import structlog

from packages.adapters.observability.json_log import service_name, set_service_name
from packages.adapters.observability.metrics import current_trace_fields
from packages.adapters.observability.otel_logs import exportable, otel_log_processor
from packages.adapters.observability.redaction import redact_processor, safe_exception_processor

# uvicorn installs its own plain-text handlers before importing the app. `uvicorn.access` is left
# alone: propagating it would undo `--no-access-log`.
_UVICORN_LOGGERS = ("uvicorn", "uvicorn.error")


class _Rendered(str):
    """A line that already went through the pipeline."""


def _inject_trace_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    event_dict.update(current_trace_fields())
    return event_dict


def _service_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    if service_name():
        event_dict.setdefault("service", service_name())
    return event_dict


_PIPELINE: tuple[Any, ...] = (
    structlog.contextvars.merge_contextvars,
    _inject_trace_processor,
    _service_processor,
    structlog.stdlib.add_log_level,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    safe_exception_processor,
    redact_processor,
)


def _renderer(json_logs: bool) -> Any:
    render: Any = (
        structlog.processors.JSONRenderer() if json_logs else structlog.dev.ConsoleRenderer()
    )

    def _render(logger: Any, method: str, event_dict: MutableMapping[str, Any]) -> _Rendered:
        return _Rendered(render(logger, method, event_dict))

    return _render


def _type_name_if_exception(value: Any) -> Any:
    return type(value).__name__ if isinstance(value, BaseException) else value


def _safe_message(record: logging.LogRecord) -> str:
    """First line of a stdlib message, with exception arguments reduced to their type names.

    Libraries append tracebacks and exception text on later lines (or as the whole message).
    """
    args: Any = record.args
    if isinstance(args, tuple):
        args = tuple(_type_name_if_exception(a) for a in args)
    elif isinstance(args, dict):  # named placeholders: `"%(err)s", {"err": exc}`
        args = {key: _type_name_if_exception(value) for key, value in args.items()}
    text = str(_type_name_if_exception(record.msg))
    with contextlib.suppress(TypeError, ValueError, KeyError):  # malformed: keep the template
        text = text % args if args else text
    first = text.strip().split("\n", 1)[0]
    return "traceback_omitted" if first.startswith("Traceback") else first


class _JsonFormatter(logging.Formatter):
    def __init__(self, render: Any) -> None:
        super().__init__()
        self._render = render

    def format(self, record: logging.LogRecord) -> str:
        if isinstance(record.msg, _Rendered):
            return str(record.msg)
        method = record.levelname.lower()
        event: MutableMapping[str, Any] = {
            "event": _safe_message(record),
            "logger": record.name,
            "exc_info": record.exc_info,
        }
        for processor in _PIPELINE:
            event = processor(None, method, event)
        if exportable(record.name):
            otel_log_processor(None, method, event)
        return str(self._render(None, method, event))


class _StdoutHandler(logging.StreamHandler):  # type: ignore[type-arg]
    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stdout  # resolved per line, so a redirected stdout is honoured
        super().emit(record)


def _log_unhandled(
    kind: type[BaseException], exc: BaseException, trace: TracebackType | None
) -> None:
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, exc, trace)
        return
    logging.getLogger("comixlab").critical("unhandled_exception", exc_info=(kind, exc, trace))


def configure_logging(*, level: str = "INFO", json_logs: bool = True, service: str = "") -> None:
    """Route structlog, stdlib, uvicorn and uncaught exceptions through one JSON pipeline."""
    set_service_name(service)
    log_level = getattr(logging, level.upper(), logging.INFO)
    render = _renderer(json_logs)
    handler = _StdoutHandler()
    handler.setFormatter(_JsonFormatter(render))
    logging.basicConfig(level=log_level, handlers=[handler], force=True)
    logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs full HTTP headers at INFO
    for name in _UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    structlog.configure(
        processors=[structlog.stdlib.filter_by_level, *_PIPELINE, otel_log_processor, render],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=False,
    )
    sys.excepthook = _log_unhandled
