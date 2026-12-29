"""ORM row <-> domain entity mapping and stage-row merge rules."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

from packages.adapters.postgres.models import (
    ExportModel,
    JobModel,
    ProjectModel,
    SourceAssetModel,
    StageRunModel,
)
from packages.core.domain import (
    ExporterBackend,
    ExportFormat,
    ExportRecord,
    ExportStatus,
    ExportTarget,
    Job,
    JobState,
    Project,
    SourceAsset,
    StageName,
    StageRun,
)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _utc_opt(value: datetime | None) -> datetime | None:
    return None if value is None else _utc(value)


def to_project(row: ProjectModel) -> Project:
    return Project(
        id=row.id,
        workspace_id=row.workspace_id,
        title=row.title,
        description=row.description,
        rights_attested=row.rights_attested,
        rights_attestation_version=row.rights_attestation_version,
        character_notes=row.character_notes,
        style_notes=row.style_notes,
        created_at=_utc(row.created_at),
    )


def to_asset(row: SourceAssetModel) -> SourceAsset:
    return SourceAsset(
        id=row.id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        object_key=row.object_key,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_at=_utc(row.created_at),
    )


def to_job(row: JobModel) -> Job:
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
                started_at=_utc_opt(s.started_at),
                completed_at=_utc_opt(s.completed_at),
            )
            for s in row.stages
        ],
        created_at=_utc(row.created_at),
    )


def to_export(row: ExportModel) -> ExportRecord:
    return ExportRecord(
        export_id=row.export_id,
        workspace_id=row.workspace_id,
        project_id=row.project_id,
        job_id=row.job_id,
        publication_key=row.publication_key,
        target=cast(ExportTarget, row.target),
        formats=cast("tuple[ExportFormat, ...]", tuple(row.formats.split(","))),
        backend=cast(ExporterBackend, row.backend),
        status=ExportStatus(row.status),
        error_code=row.error_code,
        export_key=row.export_key,
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
    )


def new_stage_models(job: Job) -> list[StageRunModel]:
    """Build ordered stage rows for a brand-new job."""
    return [
        StageRunModel(
            position=idx,
            stage=stage.stage.value,
            status=stage.status.value,
            attempt=stage.attempt,
            cache_key=stage.cache_key,
            output_key=stage.output_key,
            error_code=stage.error_code,
            started_at=stage.started_at,
            completed_at=stage.completed_at,
        )
        for idx, stage in enumerate(job.stages)
    ]


def sync_stages(row: JobModel, job: Job) -> None:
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
        elif model.status == JobState.SUCCEEDED.value or (
            model.status == JobState.WAITING_FOR_USER.value and stage.status != JobState.SUCCEEDED
        ):
            # The handler saves the terminal status first; the runner stamps the end time after.
            if model.completed_at is None and stage.status.value == model.status:
                model.completed_at = stage.completed_at
            continue
        model.stage = stage.stage.value
        model.status = stage.status.value
        is_newer_attempt = stage.attempt >= (model.attempt or 0)
        model.attempt = max(model.attempt or 0, stage.attempt)
        if model.output_key is None:  # first recorded output wins (ADR-0013)
            model.cache_key = stage.cache_key
            model.output_key = stage.output_key
        model.error_code = stage.error_code
        if stage.started_at is not None and model.started_at is None:
            model.started_at = stage.started_at
        if is_newer_attempt:  # a retry clears the failed attempt's end time; a stale writer can't
            model.completed_at = stage.completed_at
