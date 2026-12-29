"""In-memory ExportRepositoryPort for local development and unit tests."""

from __future__ import annotations

import dataclasses
import threading

from packages.core.domain import ExportRecord, ExportStatus


class InMemoryExportRepository:
    """Tenant-scoped export records; returns copies so callers cannot mutate stored state."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], ExportRecord] = {}
        self._lock = threading.Lock()

    def claim(self, record: ExportRecord) -> ExportRecord:
        with self._lock:
            for existing in self._for_job(record.workspace_id, record.job_id):
                live = existing.status != ExportStatus.FAILED
                if live and existing.fingerprint == record.fingerprint:
                    return dataclasses.replace(existing)
            self._records[(record.workspace_id, record.export_id)] = dataclasses.replace(record)
            return record

    def get(self, *, workspace_id: str, job_id: str, export_id: str) -> ExportRecord | None:
        found = self._records.get((workspace_id, export_id))
        if found is None or found.job_id != job_id:
            return None
        return dataclasses.replace(found)

    def list_for_job(
        self, *, workspace_id: str, job_id: str, limit: int | None = None
    ) -> list[ExportRecord]:
        return [dataclasses.replace(r) for r in self._for_job(workspace_id, job_id)[:limit]]

    def save(self, record: ExportRecord) -> None:
        with self._lock:
            stored = self._records.get((record.workspace_id, record.export_id))
            if stored is not None and not stored.settled:
                self._records[(record.workspace_id, record.export_id)] = dataclasses.replace(record)

    def _for_job(self, workspace_id: str, job_id: str) -> list[ExportRecord]:
        matches = [
            r for (ws, _), r in self._records.items() if ws == workspace_id and r.job_id == job_id
        ]
        return sorted(matches, key=lambda r: r.created_at, reverse=True)
