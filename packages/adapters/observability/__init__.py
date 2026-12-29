from __future__ import annotations

import logging
from collections.abc import Callable, MutableMapping
from typing import Any
from urllib.parse import unquote

import structlog

from packages.adapters.observability.instruments import latency_views
from packages.adapters.observability.json_log import emit_json, service_name, set_service_name
from packages.adapters.observability.metrics import (
    capture_stage_exception,
    current_trace_fields,
    inject_trace_context,
    record_drain_metric,
    record_stage_metric,
    stage_span,
    with_trace_context,
)
from packages.adapters.observability.otel_logs import install_logging, otel_log_processor
from packages.adapters.observability.queue_metrics import (
    record_job_outcome,
    record_queue_depth,
    record_queue_event,
    record_queue_wait,
)

__all__ = [
    "capture_stage_exception",
    "configure_logging",
    "configure_otel",
    "configure_sentry",
    "current_trace_fields",
    "emit_json",
    "flush_observability",
    "inject_trace_context",
    "parse_otlp_headers",
    "record_drain_metric",
    "record_job_outcome",
    "record_queue_depth",
    "record_queue_event",
    "record_queue_wait",
    "record_stage_metric",
    "stage_span",
    "with_trace_context",
]


def parse_otlp_headers(raw_headers: str) -> dict[str, str]:
    """Parse comma-separated `key=value` OTLP header pairs.

    Keys and values are percent-decoded per the OTel spec (`Basic%20<token>` becomes
    `Basic <token>`); sending them raw makes Grafana Cloud reject the credentials with 401.
    """
    headers: dict[str, str] = {}
    for pair in raw_headers.split(","):
        item = pair.strip()
        if not item or "=" not in item:
            continue
        key, value = item.split("=", 1)
        # Decode first, then strip: `%20` at an edge must not leave stray whitespace.
        clean_key, clean_value = unquote(key).strip(), unquote(value).strip()
        if clean_key and clean_value:
            headers[clean_key] = clean_value
    return headers


def _otlp_signal_endpoint(base_endpoint: str, signal: str) -> str:
    """Resolve per-signal OTLP HTTP URL (e.g., `/v1/traces`, `/v1/metrics`)."""
    stripped = base_endpoint.rstrip("/")
    for suffix in ("/v1/traces", "/v1/metrics", "/v1/logs"):
        if stripped.endswith(suffix):
            stripped = stripped[: -len(suffix)]
            break
    return f"{stripped}/v1/{signal}"


_LOG = logging.getLogger("comixlab.observability")


def _inject_trace_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    trace_fields = current_trace_fields()
    if trace_fields:
        event_dict.update(trace_fields)
    return event_dict


def _service_processor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    if service_name():
        event_dict.setdefault("service", service_name())
    return event_dict


def configure_logging(*, level: str = "INFO", json_logs: bool = True, service: str = "") -> None:
    """Configure structured logging with contextvars, OTel trace correlation and ``service``."""
    set_service_name(service)
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=log_level, format="%(message)s", force=True)
    logging.getLogger("azure").setLevel(logging.WARNING)  # the SDK logs full HTTP headers at INFO
    renderer: Any = (
        structlog.processors.JSONRenderer() if json_logs else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _inject_trace_processor,
            _service_processor,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            otel_log_processor,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def _scrub_sentry_event(event: Any, _hint: Any) -> Any:
    """Keep exception types and stacks but drop messages, which can embed user content."""
    for exc in (event.get("exception") or {}).get("values") or []:
        exc["value"] = "[redacted]"
    event.pop("message", None)
    return event


def configure_sentry(*, dsn: str, environment: str, traces_sample_rate: float = 0.1) -> bool:
    """Initialize Sentry SDK when a DSN is configured; safe no-op otherwise."""
    clean_dsn = dsn.strip()
    if not clean_dsn:
        return False
    import sentry_sdk

    try:
        sentry_sdk.init(
            dsn=clean_dsn,
            environment=environment,
            traces_sample_rate=traces_sample_rate,
            # Frame locals can hold transcript text and signed URLs; never send them.
            data_collection={"stack_frame_variables": False, "user_info": False},
            before_send=_scrub_sentry_event,
        )
    except Exception as exc:  # a bad DSN must not stop the API or a worker from starting
        logging.getLogger("comixlab.observability").error(
            "sentry_init_failed: %s", type(exc).__name__
        )
        return False
    return True


def configure_otel(
    *,
    service_name: str,
    environment: str,
    otlp_endpoint: str,
    otlp_headers: str = "",
    service_version: str = "0.1.0",
) -> bool:
    """Initialize OpenTelemetry OTLP HTTP tracing, metrics and logs when configured."""
    clean_endpoint = otlp_endpoint.strip()
    if not clean_endpoint:
        return False
    from opentelemetry.sdk.resources import Resource

    resource = Resource.create(
        {
            "service.name": service_name,
            "deployment.environment": environment,
            "service.version": service_version,
        }
    )
    headers = parse_otlp_headers(otlp_headers) or None
    installers: tuple[tuple[str, Callable[[str], None]], ...] = (
        ("traces", lambda url: _install_tracing(resource, url, headers)),
        ("metrics", lambda url: _install_metrics(resource, url, headers)),
        ("logs", lambda url: install_logging(resource, url, headers)),
    )
    installed = 0
    for signal, install in installers:
        try:  # bad OTLP config for one signal must not stop the service or the other signals
            install(_otlp_signal_endpoint(clean_endpoint, signal))
            installed += 1
        except Exception as exc:
            logging.getLogger("comixlab.observability").error(
                "otel_init_failed: %s %s", signal, type(exc).__name__
            )
    return installed > 0


def _install_tracing(resource: Any, url: str, headers: dict[str, str] | None) -> None:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=url, headers=headers)))
    trace.set_tracer_provider(provider)


def _install_metrics(resource: Any, url: str, headers: dict[str, str] | None) -> None:
    from opentelemetry import metrics
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=url, headers=headers))
    metrics.set_meter_provider(
        MeterProvider(resource=resource, metric_readers=[reader], views=latency_views())
    )


def _provider_for(signal: str) -> Any:
    from opentelemetry import logs, metrics, trace

    getters = {
        "trace": trace.get_tracer_provider,
        "metrics": metrics.get_meter_provider,
        "logs": logs.get_logger_provider,
    }
    return getters[signal]()


def flush_observability(timeout_millis: int = 5_000) -> None:
    """Flush pending OTel spans/metrics/logs and Sentry events before short-lived jobs exit."""
    for signal in ("trace", "metrics", "logs"):  # one failing signal must not skip the others
        try:
            provider = _provider_for(signal)
            if hasattr(provider, "force_flush"):
                provider.force_flush(timeout_millis)
        except Exception:
            pass
    try:
        import sentry_sdk

        if sentry_sdk.is_initialized():
            sentry_sdk.flush(timeout=max(0.1, timeout_millis / 1000.0))
    except Exception:
        pass
