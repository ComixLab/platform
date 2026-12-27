"""Idempotent stage runner: job/stage state machine around the per-stage handlers."""

from __future__ import annotations

from apps.worker.events import log_event
from apps.worker.handlers import StageHandlers, StageSettings
from apps.worker.handoff import StageHandoff
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    MediaAnalysisPort,
    MediaProcessorPort,
    PagePlannerPort,
    ProjectRepositoryPort,
    SpeakerDiarizationPort,
    StoragePort,
    StoryBuilderPort,
    TranscriptionPort,
    WorkflowPort,
)

# Last implemented pipeline stage; Stage 5 pauses in WAITING_FOR_USER until confirmed.
# Move this when stages 8+ land (see docs/adr).
TERMINAL_STAGE = StageName.PLAN_PAGES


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
        projects: ProjectRepositoryPort | None = None,
        settings: StageSettings | None = None,
    ) -> None:
        self._jobs = jobs
        self._handlers = StageHandlers(
            jobs=jobs,
            handoff=StageHandoff(workflow),
            storage=storage,
            media=media,
            transcriber=transcriber,
            analyzer=analyzer,
            diarizer=diarizer,
            story_builder=story_builder,
            page_planner=page_planner,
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
            return

        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if self._skip_if_settled(job, stage_run, message):
            return

        if job.state != JobState.SUCCEEDED:  # replays must not reopen a finished job
            job.state = JobState.RUNNING
        stage_run.status = JobState.RUNNING
        stage_run.attempt += 1
        self._jobs.save(job)

        try:
            self._handlers.execute(job, stage_run, message)
        except Exception as exc:
            self._record_failure(job, stage_run, message, exc, final_attempt=final_attempt)
            raise

    def _skip_if_settled(self, job: Job, stage_run: StageRun, message: StageMessage) -> bool:
        """Heal job state and skip stages that already succeeded or await the user."""
        if stage_run.status == JobState.SUCCEEDED:
            # Replay after a crash between stage save and ack: heal the job state.
            if message.stage == TERMINAL_STAGE and job.state != JobState.SUCCEEDED:
                job.state = JobState.SUCCEEDED
                self._jobs.save(job)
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
    ) -> None:
        stage_run.status = JobState.FAILED
        stage_run.error_code = type(exc).__name__
        if final_attempt or isinstance(exc, PermanentStageError):
            job.state = JobState.FAILED
        try:
            self._jobs.save(job)
        except Exception as save_exc:
            # Never let the caller ack a message whose failure was not recorded.
            raise FailureNotRecordedError(type(save_exc).__name__) from exc
        log_event(message, "stage_failed", error_code=type(exc).__name__)

    def fail_job(self, message: StageMessage, *, error_code: str) -> None:
        """Mark the job and stage FAILED without executing (e.g. retries exhausted)."""
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None or job.state in (JobState.CANCELLED, JobState.WAITING_FOR_USER):
            return
        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if job.state == JobState.SUCCEEDED:
            self._heal_checkpointed_stage(job, stage_run)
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
        job.state = JobState.FAILED
        self._jobs.save(job)
        log_event(message, "stage_failed", error_code=error_code)

    def _heal_checkpointed_stage(self, job: Job, stage_run: StageRun) -> None:
        """A later stage finished the job, so this stage's checkpointed output was consumed."""
        if stage_run.output_key and stage_run.status != JobState.SUCCEEDED:
            stage_run.status = JobState.SUCCEEDED
            stage_run.error_code = None
            self._jobs.save(job)

    @staticmethod
    def _get_or_create_stage(stages: list[StageRun], stage: StageName) -> StageRun:
        for existing in stages:
            if existing.stage == stage:
                return existing
        created = StageRun(stage=stage)
        stages.append(created)
        return created
