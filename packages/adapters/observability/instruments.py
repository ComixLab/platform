"""Cached OpenTelemetry instruments: create each once and reuse it on every record call."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import cache, wraps
from typing import Any

METER_NAME = "comixlab.worker"
_logger = logging.getLogger("comixlab.observability")


def telemetry_safe[**P](func: Callable[P, None]) -> Callable[P, None]:
    """Make a telemetry call best-effort: it must never change pipeline control flow."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            func(*args, **kwargs)
        except Exception as exc:
            _logger.warning(
                "telemetry_call_failed fn=%s error=%s", func.__name__, type(exc).__name__
            )

    return wrapper


# Stage timeouts reach 900 s and queue waits can span minutes; the SDK default buckets end at 10 s.
LATENCY_BOUNDARIES_MS = (
    100,
    500,
    1_000,
    5_000,
    10_000,
    30_000,
    60_000,
    120_000,
    300_000,
    600_000,
    900_000,
    1_800_000,
)
LATENCY_HISTOGRAMS = ("comixlab.stage.duration_ms", "comixlab.queue.wait_ms")


def latency_views() -> list[Any]:
    """Metric views giving the long-running latency histograms explicit bucket boundaries."""
    from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View

    aggregation = ExplicitBucketHistogramAggregation(boundaries=list(LATENCY_BOUNDARIES_MS))
    return [View(instrument_name=name, aggregation=aggregation) for name in LATENCY_HISTOGRAMS]


def _meter() -> Any:
    from opentelemetry import metrics

    return metrics.get_meter(METER_NAME)


@cache
def counter(name: str, description: str) -> Any | None:
    """Return the named counter, or None when OpenTelemetry is not installed."""
    try:
        return _meter().create_counter(name, description=description)
    except ImportError:
        return None


@cache
def histogram(name: str, description: str, unit: str = "ms") -> Any | None:
    """Return the named histogram, or None when OpenTelemetry is not installed."""
    try:
        return _meter().create_histogram(name, unit=unit, description=description)
    except ImportError:
        return None


@cache
def gauge(name: str, description: str) -> Any | None:
    """Return the named synchronous gauge, or None when OpenTelemetry is not installed."""
    try:
        return _meter().create_gauge(name, description=description)
    except ImportError:
        return None
