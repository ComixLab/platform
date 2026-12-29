"""Tracked state of one requested export (ADR-0020): status, error and input fingerprint."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import StrEnum

from packages.core.domain.common import utc_now
from packages.core.domain.export import ExportFormat, ExportTarget

# Bump when the renderer's output changes, so unchanged publications are rendered again.
EXPORT_RENDERER_VERSION = "1"
# An unsettled export not touched for this long has lost its queue message.
EXPORT_STALE_AFTER = timedelta(hours=1)
MAX_LISTED_EXPORTS = 20


class ExportStatus(StrEnum):
    """Lifecycle of one export; SUCCEEDED and FAILED are final."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


SETTLED_EXPORT_STATUSES = frozenset({ExportStatus.SUCCEEDED, ExportStatus.FAILED})


def export_fingerprint(
    publication_key: str, target: ExportTarget, formats: Iterable[ExportFormat]
) -> str:
    """Hash the render inputs known at request time.

    A publication key is written once (each compose mints a new one), so it stands for its bytes.
    """
    parts = (EXPORT_RENDERER_VERSION, publication_key, target, ",".join(sorted(set(formats))))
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
    status: ExportStatus = ExportStatus.QUEUED
    error_code: str | None = None
    export_key: str | None = None
    created_at: datetime = dataclasses.field(default_factory=utc_now)
    updated_at: datetime = dataclasses.field(default_factory=utc_now)

    def __post_init__(self) -> None:
        self.formats = tuple(sorted(set(self.formats)))

    @property
    def fingerprint(self) -> str:
        return export_fingerprint(self.publication_key, self.target, self.formats)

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
