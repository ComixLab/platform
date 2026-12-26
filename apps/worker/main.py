"""CLI entrypoint for ComixLab event-driven Container Apps Job workers."""

from __future__ import annotations

import json
import logging

from apps.worker.config import WorkerSettings
from apps.worker.drain import drain_media_queues
from apps.worker.wiring import build_runner, stages_for_pool

logger = logging.getLogger("comixlab.worker")


def _log_json(event: str, **extra: object) -> None:
    """Emit structured JSON log line."""
    logger.info(json.dumps({"event": event, **extra}))


def main() -> None:
    """Drain queued stages for the configured worker pool and exit."""
    cfg = WorkerSettings()
    logging.getLogger("azure").setLevel(logging.WARNING)  # SDK logs full HTTP headers at INFO
    logging.basicConfig(
        level=getattr(logging, cfg.obs_log_level.upper(), logging.INFO),
        format="%(message)s",
    )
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
    _log_json("worker_drain_completed", env=cfg.env, processed=processed)


if __name__ == "__main__":
    main()
