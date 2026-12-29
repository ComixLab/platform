"""Keep export records in step with renders, and heal a failed Stage 10 (ADR-0020)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial
from typing import TypeVar

from apps.worker.events import log_event
from apps.worker.stage_settings import StageSettings
from apps.worker.stages.common import payload_str, require_artifact_key
from apps.worker.stages.export import ExportStageResult
from apps.worker.stages.export_request import resolve_formats, resolve_target
from packages.adapters.observability import record_export_failure
from packages.core.domain import (
    DEFAULT_EXPORT_FORMATS,
    EXPORT_MISSING_ERROR,
    EXPORT_SUPERSEDED_ERROR,
    ExportRecord,
    ExportStatus,
    StageMessage,
    export_manifest_key,
    heal_export_stage,
    matches_pipeline_inputs,
    new_export_id,
)
from packages.core.errors import FailureNotRecordedError, PermanentStageError
from packages.core.export_integrity import export_is_intact
from packages.core.ports import ExportRepositoryPort, JobRepositoryPort, StoragePort

# The job was cancelled, so the export was dropped on purpose and is not counted as a failure.
CANCELLED_ERROR = "JobCancelled"

# Renders into the given export id.
Render = Callable[[str], ExportStageResult]
_T = TypeVar("_T")


class ExportTracker:
    """Records queued/running/succeeded/failed for pipeline and on-demand exports."""

    def __init__(
        self,
        jobs: JobRepositoryPort,
        exports: ExportRepositoryPort,
        storage: StoragePort,
        settings: StageSettings | None,
    ) -> None:
        self._jobs = jobs
        self._exports = exports
        self._storage = storage
        self._cfg = settings or StageSettings()

    def run_pipeline(
        self, message: StageMessage, render: Render
    ) -> tuple[str, str, ExportStageResult | None]:
        """Render Stage 10, or reuse an identical finished export.

        Returns ``(export_key, fingerprint, result)``; ``result`` is None on reuse.
        """
        record = self._claim_usable(self._pipeline_record(message))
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
        record = self._recorded(lambda: self._requested(message))
        if record is None:  # queued before export records existed
            result = render(payload_str(message, "export_id"))
            self._heal_job(message, result.export_key)
            return result
        running = record.transition(ExportStatus.RUNNING)
        if not self._recorded(lambda: self._exports.save(running)):
            log_event(message, "on_demand_export_already_settled", status=record.status.value)
            return None
        try:
            result = render(running.export_id)
        except Exception as exc:
            last = final_attempt or isinstance(exc, PermanentStageError)
            if last and not self._settled_as_rendered(message, running, heal=True):
                self._fail_requested(running, type(exc).__name__, cause=exc)
            raise
        # Heal first: a redelivery skips settled records.
        self._recorded(lambda: self._heal_job(message, result.export_key))
        self._recorded(lambda: self._succeed(running, result))
        return result

    def fail_on_demand(self, message: StageMessage, error_code: str) -> None:
        record = self._recorded(lambda: self._requested(message))
        if record is not None and not self._settled_as_rendered(message, record, heal=True):
            self._fail_requested(record, error_code)

    def fail_pipeline(self, message: StageMessage, error_code: str) -> None:
        """Mark the in-flight record matching a permanently failed Stage 10 message."""
        for record in self._unsettled_pipeline_records(message):
            if not self._settled_as_rendered(message, record):
                self._record_failure(record, error_code)

    def settle_skipped(self, message: StageMessage, export_key: str | None) -> None:
        """Close the record of a Stage 10 delivery skipped because the stage already succeeded."""
        if not export_key:
            return
        for record in self._unsettled_pipeline_records(message):
            own_key = export_manifest_key(
                record.workspace_id, record.project_id, record.job_id, record.export_id
            )
            if own_key == export_key:
                done = record.transition(ExportStatus.SUCCEEDED, export_key=export_key)
            else:
                done = record.transition(ExportStatus.FAILED, error_code=EXPORT_SUPERSEDED_ERROR)
            self._recorded(partial(self._exports.save, done))

    def _settled_as_rendered(
        self, message: StageMessage, record: ExportRecord, *, heal: bool = False
    ) -> bool:
        """Record SUCCEEDED instead of a failure when the export is already in storage.

        The manifest is written last, so an intact one proves a render finished and only the
        state write was lost. ``heal`` also completes a failed job, for on-demand messages.
        """
        if record.settled:
            return False
        export_key = export_manifest_key(
            record.workspace_id, record.project_id, record.job_id, record.export_id
        )
        try:
            intact = self._is_intact(export_key)
        except Exception as exc:  # unreadable storage proves nothing: keep the failure
            log_event(
                message,
                "export_manifest_check_failed",
                level=logging.WARNING,
                error_code=type(exc).__name__,
            )
            return False
        if not intact:
            return False
        if heal:  # first: a redelivery skips settled records
            self._recorded(lambda: self._heal_job(message, export_key))
        done = record.transition(ExportStatus.SUCCEEDED, export_key=export_key)
        self._recorded(lambda: self._exports.save(done))
        return True

    def _is_intact(self, export_key: str | None) -> bool:
        return export_is_intact(
            self._storage,
            manifest_bucket=self._cfg.story_bucket,
            exports_bucket=self._cfg.exports_bucket,
            export_key=export_key,
        )

    def _claim_usable(self, record: ExportRecord) -> ExportRecord:
        """Claim, first retiring a succeeded export whose files are gone."""
        claimed = self._exports.claim(record)
        if claimed.status != ExportStatus.SUCCEEDED or self._is_intact(claimed.export_key):
            return claimed
        self._exports.save(claimed.transition(ExportStatus.FAILED, error_code=EXPORT_MISSING_ERROR))
        return self._exports.claim(record)

    def _pipeline_record(self, message: StageMessage) -> ExportRecord:
        return ExportRecord(
            export_id=new_export_id(),
            workspace_id=message.workspace_id,
            project_id=message.project_id,
            job_id=message.job_id,
            publication_key=require_artifact_key(message, "publication_key", "publications"),
            target=resolve_target(message, self._cfg.exporter_target),
            formats=resolve_formats(message, DEFAULT_EXPORT_FORMATS),
            backend=self._cfg.exporter_backend,
        )

    def _unsettled_pipeline_records(self, message: StageMessage) -> list[ExportRecord]:
        try:
            fingerprint = self._pipeline_record(message).fingerprint
        except PermanentStageError:
            return []  # an invalid payload never got a record
        records = self._recorded(
            lambda: self._exports.list_for_job(
                workspace_id=message.workspace_id, job_id=message.job_id
            )
        )
        return [r for r in records if r.fingerprint == fingerprint and not r.settled]

    def _requested(self, message: StageMessage) -> ExportRecord | None:
        return self._exports.get(
            workspace_id=message.workspace_id,
            job_id=message.job_id,
            export_id=payload_str(message, "export_id"),
        )

    def _succeed(self, record: ExportRecord, result: ExportStageResult) -> None:
        self._exports.save(record.transition(ExportStatus.SUCCEEDED, export_key=result.export_key))

    def _fail_requested(
        self, record: ExportRecord, error_code: str, *, cause: Exception | None = None
    ) -> None:
        """Fail an on-demand export and count it for alerting, at most once per record.

        Pipeline failures are not counted here; ``stage_failed`` metrics already alert on them.
        """
        saved = self._record_failure(record, error_code, cause=cause)
        if saved and error_code != CANCELLED_ERROR:
            record_export_failure(error_code=error_code)

    def _record_failure(
        self, record: ExportRecord, error_code: str, *, cause: Exception | None = None
    ) -> bool:
        """Settle ``record`` as FAILED; False when the stored record was already settled."""
        failed = record.transition(ExportStatus.FAILED, error_code=error_code)
        return self._recorded(lambda: self._exports.save(failed), cause=cause)

    def _recorded(self, write: Callable[[], _T], *, cause: Exception | None = None) -> _T:
        """Run a state read or write; if it fails the message must not be acked."""
        try:
            return write()
        except Exception as exc:
            raise FailureNotRecordedError(type(exc).__name__) from (cause or exc)

    def _heal_job(self, message: StageMessage, export_key: str) -> None:
        """Complete a failed job when an export equal to Stage 10's succeeds."""
        target = resolve_target(message, self._cfg.exporter_target)
        formats = resolve_formats(message, DEFAULT_EXPORT_FORMATS)
        if not matches_pipeline_inputs(target, formats, self._cfg.exporter_target):
            return
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None or not heal_export_stage(job, export_key):
            return
        self._jobs.save(job)
        log_event(message, "export_stage_healed", export_key=export_key)
