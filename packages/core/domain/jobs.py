"""Job lifecycle: states, stage names, queue messages, stage runs, jobs."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from packages.core.domain.common import utc_now


class JobState(StrEnum):
    """Authoritative lifecycle states for jobs and individual stage runs."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_USER = "waiting_for_user"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageName(StrEnum):
    """Canonical pipeline stage identifiers (<product>.<pool>.<stage>)."""

    VALIDATE = "comixlab.media.validate"
    NORMALIZE = "comixlab.media.normalize"
    TRANSCRIBE = "comixlab.ai.transcribe"
    ANALYZE = "comixlab.media.analyze"
    IDENTIFY_SPEAKERS = "comixlab.ai.identify-speakers"
    BUILD_STORY = "comixlab.ai.build-story"
    PLAN_PAGES = "comixlab.ai.plan-pages"
    STYLIZE = "comixlab.media.stylize"
    COMPOSE = "comixlab.render.compose"
    EXPORT = "comixlab.render.export"


@dataclass(frozen=True)
class StageMessage:
    """Idempotent queue envelope dispatched to worker pools."""

    job_id: str
    workspace_id: str
    project_id: str
    stage: StageName
    idempotency_key: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class StageRun:
    """Checkpoint state for one pipeline stage inside a Job."""

    stage: StageName
    status: JobState = JobState.QUEUED
    attempt: int = 0
    cache_key: str | None = None
    output_key: str | None = None
    error_code: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass
class Job:
    """Pipeline execution record tracking stage-by-stage checkpoints."""

    id: str
    workspace_id: str
    project_id: str
    idempotency_key: str
    state: JobState = JobState.QUEUED
    stages: list[StageRun] = field(default_factory=list)
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class QueueReceipt:
    """Opaque acknowledgement handle for a received queue message."""

    message_id: str
    pop_receipt: str


@dataclass(frozen=True)
class QueuedStageMessage:
    """A stage message paired with its queue acknowledgement receipt."""

    message: StageMessage
    receipt: QueueReceipt
    dequeue_count: int = 1
    enqueued_at: datetime | None = None  # queue insertion time; drives queue-wait metrics
