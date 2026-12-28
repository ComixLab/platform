"""Cached OpenTelemetry instruments: create each once and reuse it on every record call."""

from __future__ import annotations

from functools import cache
from typing import Any

METER_NAME = "comixlab.worker"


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
