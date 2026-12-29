"""Keep export records in step with renders, and heal a failed Stage 10 (ADR-0020)."""

from __future__ import annotations

from collections.abc import Callable

from apps.worker.events import log_event
from apps.worker.stage_settings import StageSettings
from apps.worker.stages.common import payload_str, require_artifact_key
from apps.worker.stages.export import ExportStageResult
from apps.worker.stages.export_request import resolve_formats, resolve_target
from packages.core.domain import (
    DEFAULT_EXPORT_FORMATS,
    ExportFormat,
    ExportRecord,
    ExportStatus,
    ExportTarget,
    Job,
    JobState,
    StageMessage,
    StageName,
    export_fingerprint,
    new_export_id,
    utc_now,
)
from packages.core.errors import FailureNotRecordedError, PermanentStageError
from packages.core.ports import ExportRepositoryPort, JobRepositoryPort

# Renders into the given export id.
Render = Callable[[str], ExportStageResult]


class ExportTracker:
    """Records queued/running/succeeded/failed for pipeline and on-demand exports."""

    def __init__(
        self,
        jobs: JobRepositoryPort,
        exports: ExportRepositoryPort,
        settings: StageSettings | None,
    ) -> None:
        self._jobs = jobs
        self._exports = exports
        self._default_target = (settings or StageSettings()).exporter_target

    def run_pipeline(
        self, message: StageMessage, render: Render
    ) -> tuple[str, str, ExportStageResult | None]:
        """Render Stage 10, or reuse an identical finished export.

        Returns ``(export_key, fingerprint, result)``; ``result`` is None on reuse.
        """
        publication_key, target, formats = self._pipeline_inputs(message)
        record = self._exports.claim(
            ExportRecord(
                export_id=new_export_id(),
                workspace_id=message.workspace_id,
                project_id=message.project_id,
                job_id=message.job_id,
                publication_key=publication_key,
                target=target,
                formats=formats,
            )
        )
        if record.status == ExportStatus.SUCCEEDED and record.export_key:
            return record.export_key, record.fingerprint, None
        running = record.transition(ExportStatus.RUNNING)
        self._exports.save(running)
        result = render(running.export_id)
        self._succeed(running, result)
        return result.export_key, running.fingerprint, result

    def run_on_demand(
        self, message: StageMessage, render: Render, *, final_attempt: bool
    ) -> ExportStageResult | None:
        """Render an API-requested export; its failure is recorded here, never on the job."""
        record = self._requested(message)
        if record is None:  # queued before export records existed
            result = render(payload_str(message, "export_id"))
            self._heal_job(message, result.export_key)
            return result
        if record.settled:
            log_event(message, "on_demand_export_already_settled", status=record.status.value)
            return None
        running = record.transition(ExportStatus.RUNNING)
        self._exports.save(running)
        try:
            result = render(running.export_id)
        except Exception as exc:
            if final_attempt or isinstance(exc, PermanentStageError):
                self._record_failure(running, type(exc).__name__, cause=exc)
            raise
        self._heal_job(message, result.export_key)  # first: a redelivery skips settled records
        self._succeed(running, result)
        return result

    def fail_on_demand(self, message: StageMessage, error_code: str) -> None:
        record = self._requested(message)
        if record is not None:
            self._record_failure(record, error_code)

    def fail_pipeline(self, message: StageMessage, error_code: str) -> None:
        """Mark the in-flight record matching a permanently failed Stage 10 message."""
        try:
            fingerprint = export_fingerprint(*self._pipeline_inputs(message))
        except PermanentStageError:
            return  # an invalid payload never got a record
        for record in self._exports.list_for_job(
            workspace_id=message.workspace_id, job_id=message.job_id
        ):
            if record.fingerprint == fingerprint and not record.settled:
                self._record_failure(record, error_code)

    def _pipeline_inputs(
        self, message: StageMessage
    ) -> tuple[str, ExportTarget, tuple[ExportFormat, ...]]:
        return (
            require_artifact_key(message, "publication_key", "publications"),
            resolve_target(message, self._default_target),
            resolve_formats(message, DEFAULT_EXPORT_FORMATS),
        )

    def _requested(self, message: StageMessage) -> ExportRecord | None:
        return self._exports.get(
            workspace_id=message.workspace_id,
            job_id=message.job_id,
            export_id=payload_str(message, "export_id"),
        )

    def _succeed(self, record: ExportRecord, result: ExportStageResult) -> None:
        self._exports.save(record.transition(ExportStatus.SUCCEEDED, export_key=result.export_key))

    def _record_failure(
        self, record: ExportRecord, error_code: str, *, cause: Exception | None = None
    ) -> None:
        try:
            self._exports.save(record.transition(ExportStatus.FAILED, error_code=error_code))
        except Exception as save_exc:
            # Never let the caller ack a message whose failure was not recorded.
            raise FailureNotRecordedError(type(save_exc).__name__) from cause

    def _heal_job(self, message: StageMessage, export_key: str) -> None:
        """A successful on-demand export completes a job whose Stage 10 had failed."""
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None or job.state == JobState.CANCELLED or not _mark_healed(job, export_key):
            return
        self._jobs.save(job)
        log_event(message, "export_stage_healed", export_key=export_key)


def _mark_healed(job: Job, export_key: str) -> bool:
    stage = next((s for s in job.stages if s.stage == StageName.EXPORT), None)
    if stage is None or stage.status != JobState.FAILED:
        return False
    stage.status = JobState.SUCCEEDED
    stage.error_code = None
    stage.output_key = stage.output_key or export_key
    stage.completed_at = utc_now()
    job.state = JobState.SUCCEEDED
    return True
