"""Structured worker log events (no secrets, tokens, or raw user content)."""

from __future__ import annotations

import json
import logging

from packages.core.domain import StageMessage

logger = logging.getLogger("comixlab.worker")


def log_event(message: StageMessage, event: str, **extra: object) -> None:
    """Emit one JSON log line scoped to the message's workspace, project, job, and stage."""
    record = {
        "event": event,
        "workspace_id": message.workspace_id,
        "project_id": message.project_id,
        "job_id": message.job_id,
        "stage": message.stage.value,
        **extra,
    }
    logger.info(json.dumps(record))
