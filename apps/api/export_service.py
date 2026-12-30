"""Export use cases behind the routes: manifests, deduplicated requests, status and listing."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import structlog
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api import speaker_review as review
from apps.api.dependencies import Container
from apps.api.export_dto import ExportResponse, ExportStatusResponse, ExportSummaryDTO
from packages.adapters.observability import with_trace_context
from packages.core.domain import (
    DEFAULT_EXPORT_TARGET,
    EXPORT_MISSING_ERROR,
    EXPORT_STALE_ERROR,
    MAX_LISTED_EXPORTS,
    ExportRecord,
    ExportStatus,
    Job,
    StageMessage,
    StageName,
    export_manifest_key,
    heal_export_stage,
    is_tenant_job_artifact_key,
    matches_pipeline_inputs,
    utc_now,
)
from packages.core.errors import StorageObjectNotFoundError
from packages.core.export_integrity import export_is_intact

logger = structlog.get_logger("comixlab.api")


def load_manifest(
    container: Container, job_id: str, output_key: str, *, missing: HTTPException | None = None
) -> ExportResponse:
    """Download and validate an ExportDocument; ``missing`` is raised if there is none."""
    with tempfile.TemporaryDirectory(prefix="cxl_api_exp_") as tmp_dir:
        target = Path(tmp_dir) / "export.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=output_key,
                dest_path=target,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            if missing is not None:
                raise missing from exc
            logger.error("export_artifact_missing", job_id=job_id)
            raise HTTPException(status_code=500, detail="Export manifest unavailable") from exc
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return ExportResponse.model_validate(raw)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
            logger.error("export_artifact_corrupt", job_id=job_id)
            raise HTTPException(status_code=500, detail="Export manifest corrupt") from exc


def _expire_stale(container: Container, record: ExportRecord) -> ExportRecord:
    """Fail an export whose queue message was evidently lost, so it can be requested again."""
    if not record.is_stale(utc_now()):
        return record
    failed = record.transition(ExportStatus.FAILED, error_code=EXPORT_STALE_ERROR)
    if not container.exports.save(failed):
        return record
    logger.warning("export_expired_stale", job_id=record.job_id, export_id=record.export_id)
    return failed


def _retire_if_unusable(container: Container, record: ExportRecord) -> bool:
    """Fail an export that must not be reused: lost in the queue, or its files are gone.

    True means "claim again": also when the save is refused, because another request or a worker
    changed the record first and ``record`` is out of date.
    """
    if record.is_stale(utc_now()):
        _expire_stale(container, record)
        return True
    if record.status != ExportStatus.SUCCEEDED or export_is_intact(
        container.storage,
        manifest_bucket=container.settings.media_story_bucket,
        exports_bucket=container.settings.media_exports_bucket,
        export_key=record.export_key,
    ):
        return False
    logger.warning("export_files_missing", job_id=record.job_id, export_id=record.export_id)
    failed = record.transition(ExportStatus.FAILED, error_code=EXPORT_MISSING_ERROR)
    container.exports.save(failed)
    return True


def _heal_from_reused(container: Container, job: Job, record: ExportRecord) -> None:
    """A finished export equal to Stage 10's also completes a job whose Stage 10 failed."""
    if record.status != ExportStatus.SUCCEEDED or record.export_key is None:
        return
    if not matches_pipeline_inputs(record.target, record.formats, DEFAULT_EXPORT_TARGET):
        return
    if heal_export_stage(job, record.export_key):
        container.jobs.save(job)
        logger.info("export_stage_healed", job_id=job.id, export_id=record.export_id)


def request_export(container: Container, job: Job, record: ExportRecord) -> ExportRecord:
    """Return an identical live or finished export, else store ``record`` and enqueue it."""
    claimed = container.exports.claim(record)
    if claimed.export_id != record.export_id and _retire_if_unusable(container, claimed):
        claimed = container.exports.claim(record)
    if claimed.export_id != record.export_id:
        _heal_from_reused(container, job, claimed)
        return claimed
    _enqueue_export(container, job, record)
    return record


def _enqueue_export(container: Container, job: Job, record: ExportRecord) -> None:
    payload = {
        "publication_key": record.publication_key,
        "formats": list(record.formats),
        "target": record.target,
        "export_id": record.export_id,
    }
    message = StageMessage(
        job_id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        stage=StageName.EXPORT,
        idempotency_key=f"{job.id}:export:{record.export_id}",
        payload=with_trace_context(payload, queue=StageName.EXPORT.value),
    )
    try:
        container.workflow.enqueue_stage(message)
    except Exception as exc:
        logger.error("export_enqueue_failed", job_id=job.id, error_type=type(exc).__name__)
        container.exports.save(record.transition(ExportStatus.FAILED, error_code="EnqueueFailed"))
        raise HTTPException(status_code=503, detail="Failed to enqueue export. Try again.") from exc


def _summary(record: ExportRecord) -> ExportSummaryDTO:
    return ExportSummaryDTO(
        export_id=record.export_id,
        status=record.status,
        target=record.target,
        formats=list(record.formats),
        error_code=record.error_code,
        created_at=record.created_at.isoformat(),
    )


def _manifest_summary(manifest: ExportResponse) -> ExportSummaryDTO:
    """Describe an export made before records existed; its manifest proves it succeeded."""
    return ExportSummaryDTO(
        export_id=manifest.export_id,
        status=ExportStatus.SUCCEEDED,
        target=manifest.target,
        formats=[artifact.format for artifact in manifest.artifacts],
        created_at=manifest.created_at,
    )


def export_status(container: Container, job: Job, export_id: str) -> ExportStatusResponse:
    """Status of one export, with its manifest once succeeded; 404 if unknown."""
    record = container.exports.get(
        workspace_id=job.workspace_id, job_id=job.id, export_id=export_id
    )
    manifest = None
    if record is not None:
        record = _expire_stale(container, record)
    if record is None or record.status == ExportStatus.SUCCEEDED:
        manifest = load_manifest(
            container,
            job.id,
            export_manifest_key(job.workspace_id, job.project_id, job.id, export_id),
            missing=HTTPException(status_code=404, detail="Export not found"),
        )
    summary = _summary(record) if record else _manifest_summary(manifest)  # type: ignore[arg-type]
    return ExportStatusResponse(**summary.model_dump(), job_id=job.id, manifest=manifest)


def _unrecorded_pipeline_export(
    container: Container, job: Job, records: list[ExportRecord]
) -> ExportSummaryDTO | None:
    """The Stage 10 export of a job exported before records existed, if any."""
    stage = review.find_stage(job, StageName.EXPORT)
    key = stage.output_key if stage else None
    if not key or any(record.export_key == key for record in records):
        return None
    if not is_tenant_job_artifact_key(job.workspace_id, job.project_id, job.id, "exports", key):
        return None
    try:
        return _manifest_summary(load_manifest(container, job.id, key))
    except HTTPException:
        return None  # one unreadable old manifest must not hide the other exports


def list_exports(container: Container, job: Job) -> list[ExportSummaryDTO]:
    """The job's exports, newest first."""
    records = container.exports.list_for_job(
        workspace_id=job.workspace_id, job_id=job.id, limit=MAX_LISTED_EXPORTS
    )
    summaries = [_summary(_expire_stale(container, r)) for r in records]
    if len(records) == MAX_LISTED_EXPORTS:  # full page; an older legacy export is past it
        return summaries
    legacy = _unrecorded_pipeline_export(container, job, records)
    return summaries + ([legacy] if legacy else [])
