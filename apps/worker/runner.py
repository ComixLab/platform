"""Idempotent stage runner: job/stage state machine around the per-stage handlers."""

from __future__ import annotations

import logging
import time

from apps.worker.checkpoint import settle_checkpointed
from apps.worker.events import (
    failure_fields,
    log_event,
    trace_carrier,
)
from apps.worker.export_tracking import CANCELLED_ERROR, ExportTracker
from apps.worker.handlers import StageHandlers, StageSettings
from apps.worker.handoff import StageHandoff
from apps.worker.stages.export_request import is_on_demand_export
from packages.adapters.in_memory_exports import InMemoryExportRepository
from packages.adapters.observability import (
    capture_stage_exception,
    record_job_outcome,
    record_stage_metric,
    stage_span,
)
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun, utc_now
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import (
    ExportRepositoryPort,
    JobRepositoryPort,
    MediaAnalysisPort,
    MediaProcessorPort,
    PagePlannerPort,
    PanelStylizerPort,
    ProjectRepositoryPort,
    PublicationComposerPort,
    PublicationExporterPort,
    SpeakerDiarizationPort,
    StoragePort,
    StoryBuilderPort,
    TranscriptionPort,
    WorkflowPort,
)

# Last implemented pipeline stage; Stage 5 pauses in WAITING_FOR_USER until confirmed.
# Move this only when a stage is added after EXPORT (see docs/adr).
TERMINAL_STAGE = StageName.EXPORT


class StageRunner:
    """Executes queued pipeline stages with checkpointing and idempotency."""

    def __init__(
        self,
        *,
        jobs: JobRepositoryPort,
        workflow: WorkflowPort,
        storage: StoragePort,
        media: MediaProcessorPort,
        transcriber: TranscriptionPort | None = None,
        analyzer: MediaAnalysisPort | None = None,
        diarizer: SpeakerDiarizationPort | None = None,
        story_builder: StoryBuilderPort | None = None,
        page_planner: PagePlannerPort | None = None,
        stylizer: PanelStylizerPort | None = None,
        publication_composer: PublicationComposerPort | None = None,
        publication_exporter: PublicationExporterPort | None = None,
        projects: ProjectRepositoryPort | None = None,
        exports: ExportRepositoryPort | None = None,
        settings: StageSettings | None = None,
    ) -> None:
        self._jobs = jobs
        self._handoff = StageHandoff(workflow)
        records = exports or InMemoryExportRepository()
        self._exports = ExportTracker(jobs, records, storage, settings)
        self._handlers = StageHandlers(
            jobs=jobs,
            handoff=self._handoff,
            export_tracker=self._exports,
            storage=storage,
            media=media,
            transcriber=transcriber,
            analyzer=analyzer,
            diarizer=diarizer,
            story_builder=story_builder,
            page_planner=page_planner,
            stylizer=stylizer,
            publication_composer=publication_composer,
            publication_exporter=publication_exporter,
            projects=projects,
            settings=settings or StageSettings(),
        )

    def handle(self, message: StageMessage, *, final_attempt: bool = False) -> None:
        """Process a StageMessage, skipping cancelled jobs and already-completed stages.

        The job is marked FAILED only for permanent errors or when ``final_attempt``
        is set (queue will not redeliver); otherwise it stays RUNNING for the retry.
        """
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None:
            raise JobNotFoundError(f"Job not found: {message.job_id}")
        if job.state == JobState.CANCELLED:
            log_event(message, "stage_skipped_job_cancelled")
            if is_on_demand_export(message):
                self._exports.fail_on_demand(message, CANCELLED_ERROR)
            return

        if is_on_demand_export(message):
            self._handlers.export_on_demand(message, final_attempt=final_attempt)
            return

        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if self._skip_if_settled(job, stage_run, message):
            return
        if settle_checkpointed(self._jobs, self._handoff, job, stage_run, message):
            return

        if job.state != JobState.SUCCEEDED:  # replays must not reopen a finished job
            job.state = JobState.RUNNING
        stage_run.status = JobState.RUNNING
        stage_run.attempt += 1
        if stage_run.started_at is None:
            stage_run.started_at = utc_now()
        stage_run.completed_at = None  # a retry must not keep the failed attempt's end time
        self._jobs.save(job)

        self._execute_traced(job, stage_run, message, final_attempt=final_attempt)

    def _execute_traced(
        self, job: Job, stage_run: StageRun, message: StageMessage, *, final_attempt: bool
    ) -> None:
        start = time.perf_counter()
        with stage_span(
            message.stage.value,
            workspace_id=message.workspace_id,
            project_id=message.project_id,
            job_id=message.job_id,
            attempt=stage_run.attempt,
            carrier=trace_carrier(message),
        ):
            try:
                self._handlers.execute(job, stage_run, message)
            except Exception as exc:
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                self._handle_failure(
                    job,
                    stage_run,
                    message,
                    exc,
                    final_attempt=final_attempt,
                    duration_ms=duration_ms,
                )
                raise
            self._finish_traced_stage(job, stage_run, message, start)

    def _finish_traced_stage(
        self, job: Job, stage_run: StageRun, message: StageMessage, start: float
    ) -> None:
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        if stage_run.completed_at is None:
            stage_run.completed_at = utc_now()
            self._jobs.save(job)
        outcome = (
            "waiting_for_user" if stage_run.status == JobState.WAITING_FOR_USER else "succeeded"
        )
        record_stage_metric(stage=message.stage.value, outcome=outcome, duration_ms=duration_ms)
        if message.stage == TERMINAL_STAGE and job.state == JobState.SUCCEEDED:
            record_job_outcome(state=JobState.SUCCEEDED.value, final_stage=message.stage.value)

    def _handle_failure(
        self,
        job: Job,
        stage_run: StageRun,
        message: StageMessage,
        exc: Exception,
        *,
        final_attempt: bool,
        duration_ms: float,
    ) -> None:
        self._record_failure(
            job, stage_run, message, exc, final_attempt=final_attempt, duration_ms=duration_ms
        )
        record_stage_metric(
            stage=message.stage.value,
            outcome="failed",
            duration_ms=duration_ms,
            error_code=type(exc).__name__,
        )
        if job.state == JobState.FAILED:
            record_job_outcome(state=JobState.FAILED.value, final_stage=message.stage.value)
        if not isinstance(exc, PermanentStageError):
            capture_stage_exception(
                exc,
                stage=message.stage.value,
                job_id=message.job_id,
                workspace_id=message.workspace_id,
                attempt=stage_run.attempt,
            )

    def _skip_if_settled(self, job: Job, stage_run: StageRun, message: StageMessage) -> bool:
        """Heal job state and skip stages that already succeeded or await the user."""
        if stage_run.status == JobState.SUCCEEDED:
            # Replay after a crash between stage save and ack: heal the job state.
            if message.stage == TERMINAL_STAGE and job.state != JobState.SUCCEEDED:
                job.state = JobState.SUCCEEDED
                self._jobs.save(job)
            if message.stage == StageName.EXPORT:
                self._exports.settle_skipped(message, stage_run.output_key)
            log_event(message, "stage_skipped_already_succeeded")
            return True
        if stage_run.status == JobState.WAITING_FOR_USER:
            if job.state not in (JobState.WAITING_FOR_USER, JobState.SUCCEEDED):
                job.state = JobState.WAITING_FOR_USER
                self._jobs.save(job)
            log_event(message, "stage_skipped_waiting_for_user")
            return True
        return False

    def _record_failure(
        self,
        job: Job,
        stage_run: StageRun,
        message: StageMessage,
        exc: Exception,
        *,
        final_attempt: bool,
        duration_ms: float | None = None,
    ) -> None:
        stage_run.status = JobState.FAILED
        stage_run.error_code = type(exc).__name__
        stage_run.completed_at = utc_now()
        if final_attempt or isinstance(exc, PermanentStageError):
            job.state = JobState.FAILED
        try:
            self._jobs.save(job)
        except Exception as save_exc:
            # Never let the caller ack a message whose failure was not recorded.
            raise FailureNotRecordedError(type(save_exc).__name__) from exc
        if message.stage == StageName.EXPORT and job.state == JobState.FAILED:
            self._exports.fail_pipeline(message, type(exc).__name__)
        log_event(
            message,
            "stage_failed",
            # error while the job is lost; warning while the queue will still redeliver
            level=logging.ERROR if job.state == JobState.FAILED else logging.WARNING,
            duration_ms=duration_ms,
            **failure_fields(exc),
        )

    def fail_job(self, message: StageMessage, *, error_code: str) -> None:
        """Mark the job and stage FAILED without executing (e.g. retries exhausted)."""
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None or job.state == JobState.CANCELLED:
            return
        if is_on_demand_export(message):
            self._exports.fail_on_demand(message, error_code)
            log_event(
                message, "on_demand_export_abandoned", level=logging.WARNING, error_code=error_code
            )
            return  # a lost re-export must not fail a job whose pipeline already succeeded
        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if settle_checkpointed(
            self._jobs, self._handoff, job, stage_run, message, republish=True
        ):
            return
        if job.state in (JobState.WAITING_FOR_USER, JobState.SUCCEEDED):
            return
        if stage_run.status == JobState.SUCCEEDED:
            # Work finished but its ack was lost: heal instead of failing a healthy job.
            if message.stage == TERMINAL_STAGE:
                job.state = JobState.SUCCEEDED
                self._jobs.save(job)
            return
        if stage_run.status == JobState.WAITING_FOR_USER:
            job.state = JobState.WAITING_FOR_USER
            self._jobs.save(job)
            return
        stage_run.status = JobState.FAILED
        stage_run.error_code = error_code
        stage_run.completed_at = utc_now()
        job.state = JobState.FAILED
        self._jobs.save(job)
        if message.stage == StageName.EXPORT:
            self._exports.fail_pipeline(message, error_code)
        record_job_outcome(state=JobState.FAILED.value, final_stage=message.stage.value)
        log_event(message, "stage_failed", level=logging.ERROR, error_code=error_code)

    @staticmethod
    def _get_or_create_stage(stages: list[StageRun], stage: StageName) -> StageRun:
        for existing in stages:
            if existing.stage == stage:
                return existing
        created = StageRun(stage=stage)
        stages.append(created)
        return created
