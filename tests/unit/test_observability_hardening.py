"""Sentry data minimization, bounded DB waits and latency histogram boundaries."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from packages.adapters.observability import configure_sentry, instruments
from packages.adapters.postgres import engine as engine_module


def test_sentry_never_sends_frame_locals_or_user_info(monkeypatch: pytest.MonkeyPatch) -> None:
    import sentry_sdk

    captured: dict[str, Any] = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))
    assert configure_sentry(dsn="https://k@o1.ingest.sentry.io/1", environment="dev") is True
    assert captured["data_collection"]["stack_frame_variables"] is False
    assert captured["data_collection"]["user_info"] is False


def test_postgres_engine_bounds_connect_and_socket_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        engine_module, "create_engine", lambda url, **kwargs: seen.update(url=url, **kwargs)
    )
    engine_module.create_db_engine("postgresql://u:p@db.example/app")
    args = seen["connect_args"]
    assert seen["url"].startswith("postgresql+psycopg://")
    assert seen["pool_pre_ping"] is True and seen["pool_timeout"] > 0
    assert args["connect_timeout"] == engine_module.PG_CONNECT_TIMEOUT_S
    assert args["keepalives"] == 1 and args["tcp_user_timeout"] > 0


def test_sqlite_engine_gets_no_postgres_connect_args(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        engine_module, "create_engine", lambda url, **kwargs: seen.update(url=url, **kwargs)
    )
    engine_module.create_db_engine("sqlite:///:memory:")
    assert "connect_args" not in seen


def test_ping_caps_statement_time_on_postgres() -> None:
    executed: list[str] = []

    class _Conn:
        class dialect:  # noqa: N801 - mimics SQLAlchemy's attribute shape
            name = "postgresql"

        def __enter__(self) -> _Conn:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def execute(self, statement: Any) -> None:
            executed.append(str(statement))

    class _Engine:
        def connect(self) -> _Conn:
            return _Conn()

    engine_module.ping_db(_Engine())  # type: ignore[arg-type]
    assert "set_config" in executed[0]
    assert len(executed) == 2  # the timeout cap, then the probe


def test_latency_histograms_cover_long_stage_durations(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = InMemoryMetricReader()
    meter = MeterProvider(metric_readers=[reader], views=instruments.latency_views()).get_meter("t")
    monkeypatch.setattr(instruments, "_meter", lambda: meter)
    instruments.histogram.cache_clear()
    try:
        histogram = instruments.histogram("comixlab.stage.duration_ms", "d")
        assert histogram is not None
        histogram.record(240_000)  # a 4-minute stage must not land in the +Inf bucket
        data = reader.get_metrics_data()
        assert data is not None
        point = data.resource_metrics[0].scope_metrics[0].metrics[0].data.data_points[0]
        assert max(point.explicit_bounds) >= 900_000
        assert sum(point.bucket_counts[:-1]) == 1 and point.bucket_counts[-1] == 0
    finally:
        instruments.histogram.cache_clear()
