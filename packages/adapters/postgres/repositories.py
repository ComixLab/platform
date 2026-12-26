from __future__ import annotations

from datetime import UTC

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from packages.adapters.postgres.models import (
    JobModel,
    ProjectModel,
    SourceAssetModel,
    StageRunModel,
)
from packages.core.domain import Job, JobState, Project, SourceAsset, StageName, StageRun
from packages.core.errors import PersistenceError


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine with connection liveness checks enabled."""
    clean_url = database_url.strip()
    if not clean_url:
        raise ValueError("COMIXLAB_DATABASE_URL must be set when repository_backend=postgres")
    if clean_url.startswith("postgresql://"):
        clean_url = "postgresql+psycopg://" + clean_url[len("postgresql://") :]
    return create_engine(clean_url, pool_pre_ping=True)


def _to_project(row: ProjectModel) -> Project:
    created_at = row.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return Project(
        id=row.id,
        workspace_id=row.workspace_id,
        title=row.title,
        description=row.description,
        rights_attested=row.rights_attested,
        rights_attestation_version=row.rights_attestation_version,
        character_notes=row.character_notes,
        style_notes=row.style_notes,
        created_at=created_at,
    )


def _sync_stages(row: JobModel, job: Job) -> None:
    """Merge stage rows by stage name; never drop rows and never regress progress.

    A stale writer holding an older Job copy must not delete or downgrade stages
    another worker already checkpointed. Rows update in place (no PK churn).
    """
    by_stage = {s.stage: s for s in row.stages}
    next_position = max((s.position for s in row.stages), default=-1) + 1
    for stage in job.stages:
        model = by_stage.get(stage.stage.value)
        if model is None:
            model = StageRunModel(position=next_position)
            next_position += 1
            row.stages.append(model)
            by_stage[stage.stage.value] = model
        elif model.status == JobState.SUCCEEDED.value:
            continue
        elif (
            model.status == JobState.WAITING_FOR_USER.value
            and stage.status != JobState.SUCCEEDED
        ):
            continue
        model.stage = stage.stage.value
        model.status = stage.status.value
        model.attempt = max(model.attempt or 0, stage.attempt)
        model.cache_key = stage.cache_key
        model.output_key = stage.output_key
        model.error_code = stage.error_code


def _to_job(row: JobModel) -> Job:
    created_at = row.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    return Job(
        id=row.id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        idempotency_key=row.idempotency_key,
        state=JobState(row.state),
        stages=[
            StageRun(
                stage=StageName(s.stage),
                status=JobState(s.status),
                attempt=s.attempt,
                cache_key=s.cache_key,
                output_key=s.output_key,
                error_code=s.error_code,
            )
            for s in row.stages
        ],
        created_at=created_at,
    )


class PostgresProjectRepository:
    """Tenant-scoped SQLAlchemy implementation of ProjectRepositoryPort."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, project: Project) -> Project:
        try:
            with self._session_factory() as session:
                row = ProjectModel(
                    id=project.id,
                    workspace_id=project.workspace_id,
                    title=project.title,
                    description=project.description,
                    rights_attested=project.rights_attested,
                    rights_attestation_version=project.rights_attestation_version,
                    character_notes=project.character_notes,
                    style_notes=project.style_notes,
                    created_at=project.created_at,
                )
                session.add(row)
                session.commit()
                return project
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def get(self, *, workspace_id: str, project_id: str) -> Project | None:
        try:
            with self._session_factory() as session:
                stmt = select(ProjectModel).where(
                    ProjectModel.workspace_id == workspace_id,
                    ProjectModel.id == project_id,
                )
                row = session.scalar(stmt)
                return _to_project(row) if row is not None else None
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def save_asset(self, asset: SourceAsset) -> SourceAsset:
        try:
            with self._session_factory() as session:
                row = SourceAssetModel(
                    id=asset.id,
                    workspace_id=asset.workspace_id,
                    project_id=asset.project_id,
                    object_key=asset.object_key,
                    content_type=asset.content_type,
                    size_bytes=asset.size_bytes,
                    sha256=asset.sha256,
                    created_at=asset.created_at,
                )
                session.add(row)
                session.commit()
                return asset
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def get_latest_asset(self, *, workspace_id: str, project_id: str) -> SourceAsset | None:
        try:
            with self._session_factory() as session:
                stmt = (
                    select(SourceAssetModel)
                    .where(
                        SourceAssetModel.workspace_id == workspace_id,
                        SourceAssetModel.project_id == project_id,
                    )
                    .order_by(SourceAssetModel.created_at.desc())
                    .limit(1)
                )
                row = session.scalar(stmt)
                if row is None:
                    return None
                created_at = row.created_at
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=UTC)
                return SourceAsset(
                    id=row.id,
                    workspace_id=row.workspace_id,
                    project_id=row.project_id,
                    object_key=row.object_key,
                    content_type=row.content_type,
                    size_bytes=row.size_bytes,
                    sha256=row.sha256,
                    created_at=created_at,
                )
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc


class PostgresJobRepository:
    """Tenant-scoped SQLAlchemy implementation of JobRepositoryPort."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(self, job: Job) -> Job:
        try:
            with self._session_factory() as session:
                row = JobModel(
                    id=job.id,
                    workspace_id=job.workspace_id,
                    project_id=job.project_id,
                    idempotency_key=job.idempotency_key,
                    state=job.state.value,
                    created_at=job.created_at,
                    stages=[
                        StageRunModel(
                            position=idx,
                            stage=stage.stage.value,
                            status=stage.status.value,
                            attempt=stage.attempt,
                            cache_key=stage.cache_key,
                            output_key=stage.output_key,
                            error_code=stage.error_code,
                        )
                        for idx, stage in enumerate(job.stages)
                    ],
                )
                session.add(row)
                try:
                    session.commit()
                except IntegrityError as exc:
                    session.rollback()
                    stmt = (
                        select(JobModel)
                        .options(selectinload(JobModel.stages))
                        .where(
                            JobModel.workspace_id == job.workspace_id,
                            JobModel.project_id == job.project_id,
                            JobModel.idempotency_key == job.idempotency_key,
                        )
                    )
                    existing = session.scalar(stmt)
                    if existing is not None:
                        return _to_job(existing)
                    raise PersistenceError(str(exc)) from exc
                return job
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def get(self, *, workspace_id: str, job_id: str) -> Job | None:
        try:
            with self._session_factory() as session:
                stmt = (
                    select(JobModel)
                    .options(selectinload(JobModel.stages))
                    .where(
                        JobModel.workspace_id == workspace_id,
                        JobModel.id == job_id,
                    )
                )
                row = session.scalar(stmt)
                return _to_job(row) if row is not None else None
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def get_by_idempotency_key(
        self, *, workspace_id: str, project_id: str, idempotency_key: str
    ) -> Job | None:
        try:
            with self._session_factory() as session:
                stmt = (
                    select(JobModel)
                    .options(selectinload(JobModel.stages))
                    .where(
                        JobModel.workspace_id == workspace_id,
                        JobModel.project_id == project_id,
                        JobModel.idempotency_key == idempotency_key,
                    )
                )
                row = session.scalar(stmt)
                return _to_job(row) if row is not None else None
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    def save(self, job: Job) -> Job:
        try:
            with self._session_factory() as session:
                stmt = (
                    select(JobModel)
                    .options(selectinload(JobModel.stages))
                    .where(
                        JobModel.workspace_id == job.workspace_id,
                        JobModel.id == job.id,
                    )
                    .with_for_update()
                )
                row = session.scalar(stmt)
                if row is None:
                    raise KeyError(f"Job not found: {job.id}")

                # Terminal and WAITING_FOR_USER states must not be regressed by stale snapshots.
                if row.state not in (
                    JobState.CANCELLED.value,
                    JobState.SUCCEEDED.value,
                ) and not (
                    row.state == JobState.WAITING_FOR_USER.value
                    and job.state in (JobState.QUEUED, JobState.RUNNING)
                ):
                    row.state = job.state.value
                _sync_stages(row, job)
                session.commit()
                return job
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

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
        try:
            with self._session_factory() as session:
                stmt = (
                    select(JobModel)
                    .options(selectinload(JobModel.stages))
                    .where(
                        JobModel.workspace_id == workspace_id,
                        JobModel.id == job_id,
                    )
                    .with_for_update()
                )
                row = session.scalar(stmt)
                if row is None or row.state != JobState.WAITING_FOR_USER.value:
                    return None
                stage_row = next((s for s in row.stages if s.stage == stage.value), None)
                if stage_row is None or stage_row.status != JobState.WAITING_FOR_USER.value:
                    return None
                stage_row.status = new_stage_status.value
                if new_output_key is not None:
                    stage_row.output_key = new_output_key
                row.state = new_job_state.value
                result = _to_job(row)
                session.commit()
                return result
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc
