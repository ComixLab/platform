from __future__ import annotations

import logging
from typing import Any

import structlog


def parse_otlp_headers(raw_headers: str) -> dict[str, str]:
    """Parse comma-separated `key=value` OTLP header pairs."""
    headers: dict[str, str] = {}
    for pair in raw_headers.split(","):
        item = pair.strip()
        if not item or "=" not in item:
            continue
        key, value = item.split("=", 1)
        clean_key = key.strip()
        clean_value = value.strip()
        if clean_key and clean_value:
            headers[clean_key] = clean_value
    return headers


def configure_logging(*, level: str = "INFO", json_logs: bool = True) -> None:
    """Configure structured logging with contextvars propagation."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=log_level, format="%(message)s", force=True)

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def configure_sentry(
    *,
    dsn: str,
    environment: str,
    traces_sample_rate: float = 0.1,
) -> bool:
    """Initialize Sentry SDK when a DSN is configured; safe no-op otherwise."""
    clean_dsn = dsn.strip()
    if not clean_dsn:
        return False

    import sentry_sdk

    sentry_sdk.init(
        dsn=clean_dsn,
        environment=environment,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
    )
    return True


def configure_otel(
    *,
    service_name: str,
    environment: str,
    otlp_endpoint: str,
    otlp_headers: str = "",
) -> bool:
    """Initialize OpenTelemetry OTLP HTTP tracing when an endpoint is configured."""
    clean_endpoint = otlp_endpoint.strip()
    if not clean_endpoint:
        return False

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            "service.name": service_name,
            "deployment.environment": environment,
        }
    )
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(
        endpoint=clean_endpoint,
        headers=parse_otlp_headers(otlp_headers) or None,
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return True
