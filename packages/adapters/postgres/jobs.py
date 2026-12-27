"""Tenant-scoped SQLAlchemy implementation of JobRepositoryPort."""

from __future__ import annotations

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from packages.adapters.postgres.engine import translate_db_errors
from packages.adapters.postgres.mappers import new_stage_models, sync_stages, to_job
from packages.adapters.postgres.models import JobModel
from packages.core.domain import Job, JobState, StageName
from packages.core.errors import PersistenceError

# A stale snapshot in one of these states must not overwrite a job awaiting the user.
_STALE_OVER_WAITING = (JobState.QUEUED, JobState.RUNNING, JobState.FAILED)
_TERMINAL = (JobState.CANCELLED.value, JobState.SUCCEEDED.value)


def _job_query(workspace_id: str, **filters: str) -> Select[JobModel]:
    """SELECT a job with its stages, always scoped by workspace."""
    stmt = select(JobModel).options(selectinload(JobModel.stages))
    stmt = stmt.where(JobModel.workspace_id == workspace_id)
    for column, value in filters.items():
        stmt = stmt.where(getattr(JobModel, column) == value)
    return stmt


class PostgresJobRepository:
    """Row-locked job persistence with stage merge and monotonic state rules."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @translate_db_errors
    def create(self, job: Job) -> Job:
        with self._session_factory() as session:
            session.add(
                JobModel(
                    id=job.id,
                    workspace_id=job.workspace_id,
                    project_id=job.project_id,
                    idempotency_key=job.idempotency_key,
                    state=job.state.value,
                    created_at=job.created_at,
                    stages=new_stage_models(job),
                )
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                existing = session.scalar(
                    _job_query(
                        job.workspace_id,
                        project_id=job.project_id,
                        idempotency_key=job.idempotency_key,
                    )
                )
                if existing is None:
                    raise PersistenceError(str(exc)) from exc
                return to_job(existing)
            return job

    @translate_db_errors
    def get(self, *, workspace_id: str, job_id: str) -> Job | None:
        with self._session_factory() as session:
            row = session.scalar(_job_query(workspace_id, id=job_id))
            return to_job(row) if row is not None else None

    @translate_db_errors
    def get_by_idempotency_key(
        self, *, workspace_id: str, project_id: str, idempotency_key: str
    ) -> Job | None:
        with self._session_factory() as session:
            row = session.scalar(
                _job_query(workspace_id, project_id=project_id, idempotency_key=idempotency_key)
            )
            return to_job(row) if row is not None else None

    @translate_db_errors
    def save(self, job: Job) -> Job:
        with self._session_factory() as session:
            row = session.scalar(_job_query(job.workspace_id, id=job.id).with_for_update())
            if row is None:
                raise KeyError(f"Job not found: {job.id}")
            # Terminal and WAITING_FOR_USER states must not be regressed by stale snapshots.
            keep_waiting = (
                row.state == JobState.WAITING_FOR_USER.value and job.state in _STALE_OVER_WAITING
            )
            if row.state not in _TERMINAL and not keep_waiting:
                row.state = job.state.value
            sync_stages(row, job)
            session.commit()
            return job

    @translate_db_errors
    def transition_waiting_stage(
        self,
        *,
        workspace_id: str,
        job_id: str,
        stage: StageName,
        new_stage_status: JobState,
        new_job_state: JobState,
        new_output_key: str | None = None,
    ) -> Job | None:
        with self._session_factory() as session:
            row = session.scalar(_job_query(workspace_id, id=job_id).with_for_update())
            if row is None or row.state != JobState.WAITING_FOR_USER.value:
                return None
            stage_row = next((s for s in row.stages if s.stage == stage.value), None)
            if stage_row is None or stage_row.status != JobState.WAITING_FOR_USER.value:
                return None
            stage_row.status = new_stage_status.value
            if new_output_key is not None:
                stage_row.output_key = new_output_key
            row.state = new_job_state.value
            result = to_job(row)
            session.commit()
            return result


    @translate_db_errors
    def revert_stage_to_waiting(
        self,
        *,
        workspace_id: str,
        job_id: str,
        stage: StageName,
        expected_output_key: str,
        previous_output_key: str,
    ) -> Job | None:
        with self._session_factory() as session:
            row = session.scalar(_job_query(workspace_id, id=job_id).with_for_update())
            if row is None or row.state != JobState.RUNNING.value:
                return None
            stage_row = next((s for s in row.stages if s.stage == stage.value), None)
            if (
                stage_row is None
                or stage_row.status != JobState.SUCCEEDED.value
                or stage_row.output_key != expected_output_key
            ):
                return None
            stage_row.status = JobState.WAITING_FOR_USER.value
            stage_row.output_key = previous_output_key
            row.state = JobState.WAITING_FOR_USER.value
            result = to_job(row)
            session.commit()
            return result
