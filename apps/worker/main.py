"""CLI entrypoint for ComixLab event-driven Container Apps Job workers."""

from __future__ import annotations

import json
import logging

from apps.worker.config import WorkerSettings
from apps.worker.drain import drain_media_queues
from apps.worker.wiring import build_runner, stages_for_pool
from packages.adapters.observability import (
    configure_logging,
    configure_otel,
    configure_sentry,
    flush_observability,
    record_drain_metric,
)

logger = logging.getLogger("comixlab.worker")


def _log_json(event: str, **extra: object) -> None:
    """Emit structured JSON log line."""
    logger.info(json.dumps({"event": event, **extra}))


def _configure_worker_observability(cfg: WorkerSettings) -> None:
    configure_logging(level=cfg.obs_log_level, json_logs=cfg.obs_log_json)
    logging.getLogger("azure").setLevel(logging.WARNING)  # SDK logs full HTTP headers at INFO
    configure_sentry(
        dsn=cfg.obs_sentry_dsn.get_secret_value(),
        environment=cfg.env,
        traces_sample_rate=cfg.obs_sentry_traces_sample_rate,
    )
    configure_otel(
        service_name=cfg.obs_service_name,
        environment=cfg.env,
        otlp_endpoint=cfg.obs_otel_otlp_endpoint,
        otlp_headers=cfg.obs_otel_otlp_headers.get_secret_value(),
    )


def main() -> None:
    """Drain queued stages for the configured worker pool and exit."""
    cfg = WorkerSettings()
    _configure_worker_observability(cfg)
    try:
        runner, consumer = build_runner(cfg)
        _log_json("worker_drain_started", env=cfg.env, worker_pool=cfg.worker_pool)
        processed = drain_media_queues(
            runner=runner,
            consumer=consumer,
            stages=stages_for_pool(cfg.worker_pool),
            max_messages=cfg.worker_max_messages_per_run,
            visibility_timeout=cfg.worker_visibility_timeout_seconds,
            max_dequeue_count=cfg.worker_max_dequeue_count,
            retry_delay_seconds=cfg.worker_retry_delay_seconds,
        )
        record_drain_metric(worker_pool=cfg.worker_pool, processed=processed)
        _log_json("worker_drain_completed", env=cfg.env, processed=processed)
    finally:
        flush_observability()


if __name__ == "__main__":
    main()
