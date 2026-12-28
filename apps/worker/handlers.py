"""Per-stage handlers: run a stage function, checkpoint its result, and hand off to the next."""

from __future__ import annotations

from apps.worker.checkpoint import record_output
from apps.worker.events import log_event
from apps.worker.handoff import StageHandoff
from apps.worker.stage_settings import StageSettings
from apps.worker.stages.analyze import run_analyze_stage
from apps.worker.stages.build_story import run_build_story_stage
from apps.worker.stages.common import payload_str
from apps.worker.stages.identify_speakers import run_identify_speakers_stage
from apps.worker.stages.normalize import run_normalize_stage
from apps.worker.stages.plan_pages import run_plan_pages_stage
from apps.worker.stages.stylize import run_stylize_stage
from apps.worker.stages.transcribe import run_transcribe_stage
from apps.worker.stages.validate import run_validate_stage
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.errors import PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    MediaAnalysisPort,
    MediaProcessorPort,
    PagePlannerPort,
    PanelStylizerPort,
    ProjectRepositoryPort,
    SpeakerDiarizationPort,
    StoragePort,
    StoryBuilderPort,
    TranscriptionPort,
)

__all__ = ["StageHandlers", "StageSettings"]


class StageHandlers:
    """Dispatches a StageMessage to the matching handler; each handler checkpoints its stage."""

    def __init__(
        self,
        *,
        jobs: JobRepositoryPort,
        handoff: StageHandoff,
        storage: StoragePort,
        media: MediaProcessorPort,
        settings: StageSettings,
        projects: ProjectRepositoryPort | None = None,
        transcriber: TranscriptionPort | None = None,
        analyzer: MediaAnalysisPort | None = None,
        diarizer: SpeakerDiarizationPort | None = None,
        story_builder: StoryBuilderPort | None = None,
        page_planner: PagePlannerPort | None = None,
        stylizer: PanelStylizerPort | None = None,
    ) -> None:
        self._jobs = jobs
        self._handoff = handoff
        self._storage = storage
        self._media = media
        self._cfg = settings
        self._projects = projects
        self._transcriber = transcriber
        self._analyzer = analyzer
        self._diarizer = diarizer
        self._story_builder = story_builder
        self._page_planner = page_planner
        self._stylizer = stylizer
        self._dispatch = {
            StageName.VALIDATE: self._validate,
            StageName.NORMALIZE: self._normalize,
            StageName.TRANSCRIBE: self._transcribe,
            StageName.ANALYZE: self._analyze,
            StageName.IDENTIFY_SPEAKERS: self._identify_speakers,
            StageName.BUILD_STORY: self._build_story,
            StageName.PLAN_PAGES: self._plan_pages,
            StageName.STYLIZE: self._stylize,
        }

    def execute(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        """Run the handler for ``message.stage`` or raise NotImplementedError."""
        handler = self._dispatch.get(message.stage)
        if handler is None:
            raise NotImplementedError(f"Unsupported stage: {message.stage.value}")
        if self._handoff.resume(job, stage_run, message):
            # A previous attempt checkpointed its output before dying: re-publish that key.
            self._succeed(job, stage_run)
            log_event(message, "stage_handoff_resumed", output_key=str(stage_run.output_key))
            return
        handler(job, stage_run, message)

    def _succeed(
        self, job: Job, stage_run: StageRun, *, job_state: JobState | None = JobState.RUNNING
    ) -> None:
        """Mark the stage succeeded; set ``job_state`` (None leaves it) and persist."""
        stage_run.status = JobState.SUCCEEDED
        stage_run.error_code = None
        if job_state is not None and job.state != JobState.SUCCEEDED:
            job.state = job_state  # a replay never reopens a job a later stage already finished
        self._jobs.save(job)

    def _validate(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        cfg = self._cfg
        result = run_validate_stage(
            message,
            storage=self._storage,
            media=self._media,
            source_bucket=cfg.source_bucket,
            min_duration_ms=cfg.min_duration_ms,
            max_duration_ms=cfg.max_duration_ms,
            max_dimension=cfg.max_dimension,
        )
        if not result.is_valid:
            raise PermanentStageError("Media validation failed")
        self._handoff.normalize(job, result.object_key)
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.object_key
        self._succeed(job, stage_run, job_state=None)
        log_event(
            message, "stage_succeeded", duration_ms=result.duration_ms, cache_key=result.cache_key
        )

    def _normalize(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        cfg = self._cfg
        result = run_normalize_stage(
            message,
            storage=self._storage,
            media=self._media,
            source_bucket=cfg.source_bucket,
            working_bucket=cfg.working_bucket,
            target_fps=cfg.target_fps,
        )
        self._handoff.transcribe(job, result.audio_track_key, result.working_copy_key)
        stage_run.output_key = result.working_copy_key
        self._succeed(job, stage_run)
        log_event(message, "stage_succeeded", working_copy_key=result.working_copy_key)

    def _transcribe(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._transcriber is None:
            raise RuntimeError("TranscriptionPort is not configured")
        working_copy_key = payload_str(message, "working_copy_key")
        if not working_copy_key:
            raise PermanentStageError("Missing working_copy_key for analyze enqueue")
        result = run_transcribe_stage(
            message,
            storage=self._storage,
            transcriber=self._transcriber,
            working_bucket=self._cfg.working_bucket,
            story_bucket=self._cfg.story_bucket,
            language=self._cfg.asr_language,
        )
        transcript_key = record_output(
            self._jobs, job, stage_run, output_key=result.transcript_key, cache_key=result.cache_key
        )
        self._handoff.analyze(job, working_copy_key, transcript_key)
        self._succeed(job, stage_run)
        log_event(
            message, "stage_succeeded", language=result.language,
            segment_count=result.segment_count, word_count=result.word_count,
            duration_ms=result.duration_ms, transcript_key=result.transcript_key,
        )

    def _analyze(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._analyzer is None:
            raise RuntimeError("MediaAnalysisPort is not configured")
        # Fail fast: Stage 5 needs the transcript key, so don't burn analysis time without it.
        transcript_key = payload_str(message, "transcript_key")
        if not transcript_key:
            raise PermanentStageError("Missing transcript_key in analyze payload")
        result = run_analyze_stage(
            message,
            storage=self._storage,
            analyzer=self._analyzer,
            working_bucket=self._cfg.working_bucket,
            story_bucket=self._cfg.story_bucket,
            max_frames=self._cfg.media_analyze_max_frames,
        )
        analysis_key = record_output(
            self._jobs, job, stage_run, output_key=result.analysis_key, cache_key=result.cache_key
        )
        self._handoff.identify_speakers(job, transcript_key, analysis_key)
        self._succeed(job, stage_run)
        log_event(
            message, "stage_succeeded", analyzer_id=result.analyzer_id,
            shot_count=result.shot_count, frame_count=result.frame_count,
            face_count=result.face_count, duration_ms=result.duration_ms,
            analysis_key=result.analysis_key,
        )

    def _character_notes(self, job: Job) -> str | None:
        if self._projects is None:
            return None
        project = self._projects.get(workspace_id=job.workspace_id, project_id=job.project_id)
        return project.character_notes if project is not None else None

    def _identify_speakers(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._diarizer is None:
            raise RuntimeError("SpeakerDiarizationPort is not configured")
        result = run_identify_speakers_stage(
            message,
            storage=self._storage,
            diarizer=self._diarizer,
            story_bucket=self._cfg.story_bucket,
            character_notes=self._character_notes(job),
        )
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.speakers_key
        stage_run.status = JobState.WAITING_FOR_USER
        stage_run.error_code = None
        job.state = JobState.WAITING_FOR_USER
        self._jobs.save(job)
        log_event(
            message, "stage_waiting_for_user", diarizer_id=result.diarizer_id,
            speaker_count=result.speaker_count, turn_count=result.turn_count,
            speakers_key=result.speakers_key,
        )

    def _build_story(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._story_builder is None:
            raise RuntimeError("StoryBuilderPort is not configured")
        analysis_key = payload_str(message, "analysis_key")
        if not analysis_key:
            raise PermanentStageError("Missing analysis_key in build-story payload")
        result = run_build_story_stage(
            message,
            storage=self._storage,
            story_builder=self._story_builder,
            story_bucket=self._cfg.story_bucket,
        )
        story_key = record_output(
            self._jobs, job, stage_run, output_key=result.story_key, cache_key=result.cache_key
        )
        self._handoff.plan_pages(job, story_key, analysis_key)
        self._succeed(job, stage_run)
        log_event(
            message, "stage_succeeded", builder_id=result.builder_id,
            scene_count=result.scene_count, beat_count=result.beat_count,
            character_count=result.character_count, story_key=result.story_key,
        )

    def _plan_pages(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._page_planner is None:
            raise RuntimeError("PagePlannerPort is not configured")
        result = run_plan_pages_stage(
            message,
            storage=self._storage,
            page_planner=self._page_planner,
            story_bucket=self._cfg.story_bucket,
            default_target_pages=self._cfg.page_planner_target_pages,
        )
        page_plan_key = record_output(
            self._jobs, job, stage_run, output_key=result.page_plan_key, cache_key=result.cache_key
        )
        self._handoff.stylize(job, page_plan_key)
        self._succeed(job, stage_run)
        log_event(
            message, "stage_succeeded", planner_id=result.planner_id,
            page_count=result.page_count, panel_count=result.panel_count,
            bubble_count=result.bubble_count, page_plan_key=result.page_plan_key,
        )

    def _stylize(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._stylizer is None:
            raise RuntimeError("PanelStylizerPort is not configured")
        result = run_stylize_stage(
            message,
            storage=self._storage,
            stylizer=self._stylizer,
            working_bucket=self._cfg.working_bucket,
            story_bucket=self._cfg.story_bucket,
            panel_bucket=self._cfg.panel_bucket,
            default_style=self._cfg.stylizer_style,
            max_dimension=self._cfg.stylizer_max_dimension,
            timeout_seconds=self._cfg.stylizer_timeout_s,
        )
        stage_run.cache_key = result.cache_key
        stage_run.output_key = result.stylized_key
        stage_run.status = JobState.SUCCEEDED
        stage_run.error_code = None
        job.state = JobState.SUCCEEDED
        self._jobs.save(job)
        log_event(
            message, "stage_succeeded", stylizer_id=result.stylizer_id,
            style_preset=result.style_preset, panel_count=result.panel_count,
            placeholder_count=result.placeholder_count, total_bytes=result.total_bytes,
            stylized_key=result.stylized_key,
        )
