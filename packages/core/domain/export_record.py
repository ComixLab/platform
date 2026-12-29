"""Tracked state of one requested export (ADR-0020): status, error and input fingerprint."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import StrEnum

from packages.core.domain.common import utc_now
from packages.core.domain.export import (
    DEFAULT_EXPORT_FORMATS,
    DEFAULT_EXPORTER_BACKEND,
    ExporterBackend,
    ExportFormat,
    ExportTarget,
)
from packages.core.domain.jobs import Job, JobState, StageName

# Bump when the renderer's output changes, so unchanged publications are rendered again.
EXPORT_RENDERER_VERSION = "1"
# An unsettled export not touched for this long has lost its queue message.
EXPORT_STALE_AFTER = timedelta(hours=1)
MAX_LISTED_EXPORTS = 20
# Failed by age alone: the worker may still hold the message, so it can revive the record.
EXPORT_STALE_ERROR = "ExportStale"
# A succeeded export whose manifest or files are gone from storage.
EXPORT_MISSING_ERROR = "ExportMissing"
# The pipeline stage finished with another export's output.
EXPORT_SUPERSEDED_ERROR = "ExportSuperseded"


class ExportStatus(StrEnum):
    """Lifecycle of one export; SUCCEEDED and FAILED are final."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


SETTLED_EXPORT_STATUSES = frozenset({ExportStatus.SUCCEEDED, ExportStatus.FAILED})


def export_fingerprint(
    publication_key: str,
    target: ExportTarget,
    formats: Iterable[ExportFormat],
    backend: ExporterBackend,
) -> str:
    """Hash the render inputs known at request time.

    A publication key is written once (each compose mints a new one), so it stands for its bytes.
    """
    joined = ",".join(sorted(set(formats)))
    parts = (EXPORT_RENDERER_VERSION, backend, publication_key, target, joined)
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


@dataclasses.dataclass
class ExportRecord:
    """One export of a job's publication, pipeline-run or requested on demand."""

    export_id: str
    workspace_id: str
    project_id: str
    job_id: str
    publication_key: str
    target: ExportTarget
    formats: tuple[ExportFormat, ...]
    backend: ExporterBackend = DEFAULT_EXPORTER_BACKEND
    status: ExportStatus = ExportStatus.QUEUED
    error_code: str | None = None
    export_key: str | None = None
    created_at: datetime = dataclasses.field(default_factory=utc_now)
    updated_at: datetime = dataclasses.field(default_factory=utc_now)

    def __post_init__(self) -> None:
        self.formats = tuple(sorted(set(self.formats)))

    @property
    def fingerprint(self) -> str:
        return export_fingerprint(self.publication_key, self.target, self.formats, self.backend)

    @property
    def settled(self) -> bool:
        return self.status in SETTLED_EXPORT_STATUSES

    def is_stale(self, now: datetime) -> bool:
        return not self.settled and now - self.updated_at > EXPORT_STALE_AFTER

    def transition(
        self, status: ExportStatus, *, error_code: str | None = None, export_key: str | None = None
    ) -> ExportRecord:
        """Return a copy moved to ``status`` with a fresh ``updated_at``."""
        return dataclasses.replace(
            self,
            status=status,
            error_code=error_code,
            export_key=export_key or self.export_key,
            updated_at=utc_now(),
        )


def accepts_update(stored: ExportRecord, incoming: ExportRecord) -> bool:
    """Whether a repository may overwrite ``stored`` with ``incoming``.

    Settled records are final, except: a succeeded one can be retired when its files are gone,
    and one expired only by age can be revived, or completed, by the worker rendering it.
    """
    if not stored.settled:
        return True
    if stored.status == ExportStatus.SUCCEEDED:
        return incoming.error_code == EXPORT_MISSING_ERROR
    revival = (ExportStatus.RUNNING, ExportStatus.SUCCEEDED)
    return stored.error_code == EXPORT_STALE_ERROR and incoming.status in revival


def matches_pipeline_inputs(
    target: ExportTarget, formats: Iterable[ExportFormat], pipeline_target: ExportTarget
) -> bool:
    """True when an export renders what pipeline Stage 10 would have."""
    return target == pipeline_target and set(formats) == set(DEFAULT_EXPORT_FORMATS)


def heal_export_stage(job: Job, export_key: str) -> bool:
    """Complete a FAILED job whose Stage 10 failed; True when ``job`` was changed.

    A job that is still running is left alone: its pipeline export will retry.
    """
    stage = next((s for s in job.stages if s.stage == StageName.EXPORT), None)
    if job.state != JobState.FAILED or stage is None or stage.status != JobState.FAILED:
        return False
    stage.status = JobState.SUCCEEDED
    stage.error_code = None
    stage.output_key = stage.output_key or export_key
    stage.completed_at = utc_now()
    job.state = JobState.SUCCEEDED
    return True
