"""Idempotent stage runner dispatching Stages 1-5 (validate through identify-speakers)."""

from __future__ import annotations

import json
import logging

from apps.worker.stages.analyze import run_analyze_stage
from apps.worker.stages.identify_speakers import run_identify_speakers_stage
from apps.worker.stages.normalize import run_normalize_stage
from apps.worker.stages.transcribe import run_transcribe_stage
from apps.worker.stages.validate import run_validate_stage
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.errors import FailureNotRecordedError, JobNotFoundError, PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    MediaAnalysisPort,
    MediaProcessorPort,
    ProjectRepositoryPort,
    SpeakerDiarizationPort,
    StoragePort,
    TranscriptionPort,
    WorkflowPort,
)

logger = logging.getLogger("comixlab.worker")

# Last implemented pipeline stage; Stage 5 pauses in WAITING_FOR_USER until confirmed.
# Move this when stages 6+ land (see docs/adr).
TERMINAL_STAGE = StageName.IDENTIFY_SPEAKERS


def _log_event(message: StageMessage, event: str, **extra: object) -> None:
    """Emit structured JSON log without secrets, tokens, or raw user content."""
    record = {
        "event": event,
        "workspace_id": message.workspace_id,
        "project_id": message.project_id,
        "job_id": message.job_id,
        "stage": message.stage.value,
        **extra,
    }
    logger.info(json.dumps(record))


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
        projects: ProjectRepositoryPort | None = None,
        source_bucket: str = "cxl-source-videos-dev",
        working_bucket: str = "cxl-working-media-dev",
        story_bucket: str = "cxl-story-documents-dev",
        asr_language: str | None = None,
        media_analyze_max_frames: int = 120,
        min_duration_ms: int = 1_000,
        max_duration_ms: int = 1_800_000,
        max_dimension: int = 4096,
        target_fps: int = 30,
    ) -> None:
        self._jobs = jobs
        self._workflow = workflow
        self._storage = storage
        self._media = media
        self._transcriber = transcriber
        self._analyzer = analyzer
        self._diarizer = diarizer
        self._projects = projects
        self._source_bucket = source_bucket
        self._working_bucket = working_bucket
        self._story_bucket = story_bucket
        self._asr_language = asr_language
        self._min_duration_ms = min_duration_ms
        self._max_duration_ms = max_duration_ms
        self._max_dimension = max_dimension
        self._target_fps = target_fps
        self._media_analyze_max_frames = media_analyze_max_frames

    def handle(self, message: StageMessage, *, final_attempt: bool = False) -> None:
        """Process a StageMessage, skipping cancelled jobs and already-completed stages.

        The job is marked FAILED only for permanent errors or when ``final_attempt``
        is set (queue will not redeliver); otherwise it stays RUNNING for the retry.
        """
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None:
            raise JobNotFoundError(f"Job not found: {message.job_id}")
        if job.state == JobState.CANCELLED:
            _log_event(message, "stage_skipped_job_cancelled")
            return

        stage_run = self._get_or_create_stage(job.stages, message.stage)
        if stage_run.status == JobState.SUCCEEDED:
            # Replay after a crash between stage save and ack: heal the job state.
            if message.stage == TERMINAL_STAGE and job.state != JobState.SUCCEEDED:
                job.state = JobState.SUCCEEDED
                self._jobs.save(job)
            _log_event(message, "stage_skipped_already_succeeded")
            return
        if stage_run.status == JobState.WAITING_FOR_USER:
            if job.state not in (JobState.WAITING_FOR_USER, JobState.SUCCEEDED):
                job.state = JobState.WAITING_FOR_USER
                self._jobs.save(job)
            _log_event(message, "stage_skipped_waiting_for_user")
            return

        job.state = JobState.RUNNING
        stage_run.status = JobState.RUNNING
        stage_run.attempt += 1
        self._jobs.save(job)

        try:
            self._execute_stage(job, stage_run, message)
        except Exception as exc:
            stage_run.status = JobState.FAILED
            stage_run.error_code = type(exc).__name__
            if final_attempt or isinstance(exc, PermanentStageError):
                job.state = JobState.FAILED
            try:
                self._jobs.save(job)
            except Exception as save_exc:
                # Never let the caller ack a message whose failure was not recorded.
                raise FailureNotRecordedError(type(save_exc).__name__) from exc
            _log_event(message, "stage_failed", error_code=type(exc).__name__)
            raise

    def fail_job(self, message: StageMessage, *, error_code: str) -> None:
        """Mark the job and stage FAILED without executing (e.g. retries exhausted)."""
        job = self._jobs.get(workspace_id=message.workspace_id, job_id=message.job_id)
        if job is None or job.state in (
            JobState.CANCELLED,
            JobState.SUCCEEDED,
            JobState.WAITING_FOR_USER,
        ):
            return
        stage_run = self._get_or_create_stage(job.stages, message.stage)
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
        _log_event(message, "stage_failed", error_code=error_code)

    def _execute_stage(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if message.stage == StageName.VALIDATE:
            self._run_validate(job, stage_run, message)
            return
        if message.stage == StageName.NORMALIZE:
            self._run_normalize(job, stage_run, message)
            return
        if message.stage == StageName.TRANSCRIBE:
            self._run_transcribe(job, stage_run, message)
            return
        if message.stage == StageName.ANALYZE:
            self._run_analyze(job, stage_run, message)
            return
        if message.stage == StageName.IDENTIFY_SPEAKERS:
            self._run_identify_speakers(job, stage_run, message)
            return
        raise NotImplementedError(f"Unsupported stage: {message.stage.value}")

    def _run_validate(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        validation = run_validate_stage(
            message,
            storage=self._storage,
            media=self._media,
            source_bucket=self._source_bucket,
            min_duration_ms=self._min_duration_ms,
            max_duration_ms=self._max_duration_ms,
            max_dimension=self._max_dimension,
        )
        if not validation.is_valid:
            raise PermanentStageError("Media validation failed")
        self._enqueue_normalize(job, validation.object_key)
        stage_run.status = JobState.SUCCEEDED
        stage_run.cache_key = validation.cache_key
        stage_run.output_key = validation.object_key
        self._jobs.save(job)
        _log_event(
            message,
            "stage_succeeded",
            duration_ms=validation.duration_ms,
            cache_key=validation.cache_key,
        )

    def _run_normalize(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        normalization = run_normalize_stage(
            message,
            storage=self._storage,
            media=self._media,
            source_bucket=self._source_bucket,
            working_bucket=self._working_bucket,
            target_fps=self._target_fps,
        )
        self._enqueue_transcribe(
            job,
            normalization.audio_track_key,
            normalization.working_copy_key,
        )
        stage_run.status = JobState.SUCCEEDED
        stage_run.output_key = normalization.working_copy_key
        job.state = JobState.RUNNING
        self._jobs.save(job)
        _log_event(
            message,
            "stage_succeeded",
            working_copy_key=normalization.working_copy_key,
        )

    def _run_transcribe(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._transcriber is None:
            raise RuntimeError("TranscriptionPort is not configured")
        working_copy_key = str(message.payload.get("working_copy_key", "")).strip()
        if not working_copy_key:
            raise PermanentStageError("Missing working_copy_key for analyze enqueue")
        result = run_transcribe_stage(
            message,
            storage=self._storage,
            transcriber=self._transcriber,
            working_bucket=self._working_bucket,
            story_bucket=self._story_bucket,
            language=self._asr_language,
        )
        self._enqueue_analyze(job, working_copy_key, result.transcript_key)
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.transcript_key
        stage_run.status = JobState.SUCCEEDED
        job.state = JobState.RUNNING
        self._jobs.save(job)
        _log_event(
            message,
            "stage_succeeded",
            language=result.language,
            segment_count=result.segment_count,
            word_count=result.word_count,
            duration_ms=result.duration_ms,
            transcript_key=result.transcript_key,
        )

    def _run_analyze(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._analyzer is None:
            raise RuntimeError("MediaAnalysisPort is not configured")
        # Fail fast: Stage 5 needs the transcript key, so don't burn analysis time without it.
        transcript_key = str(message.payload.get("transcript_key", "")).strip()
        if not transcript_key:
            raise PermanentStageError("Missing transcript_key in analyze payload")
        result = run_analyze_stage(
            message,
            storage=self._storage,
            analyzer=self._analyzer,
            working_bucket=self._working_bucket,
            story_bucket=self._story_bucket,
            max_frames=self._media_analyze_max_frames,
        )
        self._enqueue_identify_speakers(job, transcript_key, result.analysis_key)
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.analysis_key
        stage_run.status = JobState.SUCCEEDED
        job.state = JobState.RUNNING
        self._jobs.save(job)
        _log_event(
            message,
            "stage_succeeded",
            analyzer_id=result.analyzer_id,
            shot_count=result.shot_count,
            frame_count=result.frame_count,
            face_count=result.face_count,
            duration_ms=result.duration_ms,
            analysis_key=result.analysis_key,
        )

    def _run_identify_speakers(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._diarizer is None:
            raise RuntimeError("SpeakerDiarizationPort is not configured")
        character_notes: str | None = None
        if self._projects is not None:
            project = self._projects.get(workspace_id=job.workspace_id, project_id=job.project_id)
            if project is not None:
                character_notes = project.character_notes
        result = run_identify_speakers_stage(
            message,
            storage=self._storage,
            diarizer=self._diarizer,
            story_bucket=self._story_bucket,
            character_notes=character_notes,
        )
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.speakers_key
        stage_run.status = JobState.WAITING_FOR_USER
        job.state = JobState.WAITING_FOR_USER
        self._jobs.save(job)
        _log_event(
            message,
            "stage_waiting_for_user",
            diarizer_id=result.diarizer_id,
            speaker_count=result.speaker_count,
            turn_count=result.turn_count,
            speakers_key=result.speakers_key,
        )

    def _enqueue_normalize(self, job: Job, object_key: str) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=StageName.NORMALIZE,
                idempotency_key=f"{job.id}:normalize",
                payload={"object_key": object_key},
            )
        )

    def _enqueue_transcribe(
        self,
        job: Job,
        audio_track_key: str,
        working_copy_key: str,
    ) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=StageName.TRANSCRIBE,
                idempotency_key=f"{job.id}:transcribe",
                payload={
                    "audio_track_key": audio_track_key,
                    "working_copy_key": working_copy_key,
                },
            )
        )

    def _enqueue_analyze(
        self,
        job: Job,
        working_copy_key: str,
        transcript_key: str,
    ) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=StageName.ANALYZE,
                idempotency_key=f"{job.id}:analyze",
                payload={
                    "working_copy_key": working_copy_key,
                    "transcript_key": transcript_key,
                },
            )
        )

    def _enqueue_identify_speakers(
        self,
        job: Job,
        transcript_key: str,
        analysis_key: str,
    ) -> None:
        self._workflow.enqueue_stage(
            StageMessage(
                job_id=job.id,
                workspace_id=job.workspace_id,
                project_id=job.project_id,
                stage=StageName.IDENTIFY_SPEAKERS,
                idempotency_key=f"{job.id}:identify-speakers",
                payload={
                    "transcript_key": transcript_key,
                    "analysis_key": analysis_key,
                },
            )
        )

    @staticmethod
    def _get_or_create_stage(stages: list[StageRun], stage: StageName) -> StageRun:
        for existing in stages:
            if existing.stage == stage:
                return existing
        created = StageRun(stage=stage)
        stages.append(created)
        return created
