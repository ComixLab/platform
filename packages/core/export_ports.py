"""Hexagonal Port for export records (ADR-0020)."""

from __future__ import annotations

from typing import Protocol

from packages.core.domain import ExportRecord


class ExportRepositoryPort(Protocol):
    """Tenant-scoped repository: every query MUST filter by workspace_id."""

    def claim(self, record: ExportRecord) -> ExportRecord:
        """Atomically return the job's non-failed export with the same fingerprint, else
        store ``record`` and return it."""
        ...

    def get(self, *, workspace_id: str, job_id: str, export_id: str) -> ExportRecord | None: ...

    def list_for_job(
        self, *, workspace_id: str, job_id: str, limit: int | None = None
    ) -> list[ExportRecord]:
        """Return the job's exports, newest first, at most ``limit`` of them."""
        ...

    def save(self, record: ExportRecord) -> bool:
        """Update a stored export if ``accepts_update`` allows it; False when refused.

        A revival is also refused when another live export has the same fingerprint.
        """
        ...
