"""Tenant-scoped SQLAlchemy implementation of ExportRepositoryPort."""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from packages.adapters.postgres.engine import translate_db_errors
from packages.adapters.postgres.mappers import to_export
from packages.adapters.postgres.models import ExportModel
from packages.core.domain import (
    SETTLED_EXPORT_STATUSES,
    ExportFormat,
    ExportRecord,
    ExportStatus,
)
from packages.core.errors import PersistenceError


def _new_model(record: ExportRecord) -> ExportModel:
    formats: tuple[ExportFormat, ...] = record.formats
    return ExportModel(
        export_id=record.export_id,
        workspace_id=record.workspace_id,
        project_id=record.project_id,
        job_id=record.job_id,
        publication_key=record.publication_key,
        fingerprint=record.fingerprint,
        target=record.target,
        formats=",".join(formats),
        status=record.status.value,
        error_code=record.error_code,
        export_key=record.export_key,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class PostgresExportRepository:
    """Export rows; a partial unique index keeps one non-failed export per fingerprint."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @translate_db_errors
    def claim(self, record: ExportRecord) -> ExportRecord:
        existing = self._find_live(record)
        if existing is not None:
            return existing
        with self._session_factory() as session:
            session.add(_new_model(record))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                winner = self._find_live(record)  # a concurrent request inserted first
                if winner is None:
                    raise PersistenceError(type(exc).__name__) from exc
                return winner
        return record

    @translate_db_errors
    def get(self, *, workspace_id: str, job_id: str, export_id: str) -> ExportRecord | None:
        stmt = select(ExportModel).where(
            ExportModel.workspace_id == workspace_id,
            ExportModel.job_id == job_id,
            ExportModel.export_id == export_id,
        )
        with self._session_factory() as session:
            row = session.scalar(stmt)
            return to_export(row) if row is not None else None

    @translate_db_errors
    def list_for_job(
        self, *, workspace_id: str, job_id: str, limit: int | None = None
    ) -> list[ExportRecord]:
        stmt = (
            select(ExportModel)
            .where(ExportModel.workspace_id == workspace_id, ExportModel.job_id == job_id)
            .order_by(ExportModel.created_at.desc())
            .limit(limit)
        )
        with self._session_factory() as session:
            return [to_export(row) for row in session.scalars(stmt)]

    @translate_db_errors
    def save(self, record: ExportRecord) -> None:
        settled = [status.value for status in SETTLED_EXPORT_STATUSES]
        stmt = (
            update(ExportModel)
            .where(
                ExportModel.workspace_id == record.workspace_id,
                ExportModel.export_id == record.export_id,
                ExportModel.status.not_in(settled),
            )
            .values(
                status=record.status.value,
                error_code=record.error_code,
                export_key=record.export_key,
                updated_at=record.updated_at,
            )
        )
        with self._session_factory() as session:
            session.execute(stmt)
            session.commit()

    def _find_live(self, record: ExportRecord) -> ExportRecord | None:
        stmt = select(ExportModel).where(
            ExportModel.workspace_id == record.workspace_id,
            ExportModel.job_id == record.job_id,
            ExportModel.fingerprint == record.fingerprint,
            ExportModel.status != ExportStatus.FAILED.value,
        )
        with self._session_factory() as session:
            row = session.scalar(stmt)
            return to_export(row) if row is not None else None
