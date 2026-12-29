"""Story-to-panel stage handlers (Stages 6-8), mixed into ``StageHandlers``."""

from __future__ import annotations

from functools import partial
from typing import Any

from apps.worker.checkpoint import record_output
from apps.worker.events import log_event, trace_carrier
from apps.worker.export_tracking import ExportTracker
from apps.worker.handoff import StageHandoff
from apps.worker.stage_settings import StageSettings
from apps.worker.stages.build_story import run_build_story_stage
from apps.worker.stages.common import payload_str
from apps.worker.stages.compose import run_compose_stage
from apps.worker.stages.export import ExportStageResult, run_export_stage
from apps.worker.stages.plan_pages import run_plan_pages_stage
from apps.worker.stages.stylize import run_stylize_stage
from packages.adapters.observability import stage_span
from packages.core.domain import Job, JobState, StageMessage, StageRun
from packages.core.errors import PermanentStageError
from packages.core.ports import (
    JobRepositoryPort,
    PagePlannerPort,
    PanelStylizerPort,
    PublicationComposerPort,
    PublicationExporterPort,
    StoragePort,
    StoryBuilderPort,
)


class StoryStageHandlers:
    """Handlers for build-story, plan-pages and stylize; state is provided by StageHandlers."""

    _jobs: JobRepositoryPort
    _handoff: StageHandoff
    _storage: StoragePort
    _cfg: StageSettings
    _story_builder: StoryBuilderPort | None
    _page_planner: PagePlannerPort | None
    _stylizer: PanelStylizerPort | None
    _publication_composer: PublicationComposerPort | None
    _publication_exporter: PublicationExporterPort | None
    export_tracker: ExportTracker

    def _succeed(
        self, job: Job, stage_run: StageRun, *, job_state: JobState | None = JobState.RUNNING
    ) -> None:
        raise NotImplementedError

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
            message,
            "stage_succeeded",
            builder_id=result.builder_id,
            scene_count=result.scene_count,
            beat_count=result.beat_count,
            character_count=result.character_count,
            story_key=result.story_key,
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
            message,
            "stage_succeeded",
            planner_id=result.planner_id,
            page_count=result.page_count,
            panel_count=result.panel_count,
            bubble_count=result.bubble_count,
            page_plan_key=result.page_plan_key,
        )

    def _stylize(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._stylizer is None:
            raise RuntimeError("PanelStylizerPort is not configured")
        page_plan_key = payload_str(message, "page_plan_key")
        if not page_plan_key:
            raise PermanentStageError("Missing page_plan_key in stylize payload")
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
        stylized_key = record_output(
            self._jobs, job, stage_run, output_key=result.stylized_key, cache_key=result.cache_key
        )
        self._handoff.compose(job, page_plan_key, stylized_key)
        self._succeed(job, stage_run)
        log_event(
            message,
            "stage_succeeded",
            stylizer_id=result.stylizer_id,
            style_preset=result.style_preset,
            panel_count=result.panel_count,
            placeholder_count=result.placeholder_count,
            total_bytes=result.total_bytes,
            stylized_key=result.stylized_key,
        )
    def _compose(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        if self._publication_composer is None:
            raise RuntimeError("PublicationComposerPort is not configured")
        result = run_compose_stage(
            message,
            storage=self._storage,
            composer=self._publication_composer,
            story_bucket=self._cfg.story_bucket,
            panel_bucket=self._cfg.panel_bucket,
            default_page_format=self._cfg.composer_page_format,
            default_dpi=self._cfg.composer_dpi,
        )
        pub_key = record_output(
            self._jobs,
            job,
            stage_run,
            output_key=result.publication_key,
            cache_key=result.cache_key,
        )
        self._handoff.export(job, pub_key)
        self._succeed(job, stage_run)
        log_event(
            message,
            "stage_succeeded",
            composer_id=result.composer_id,
            publication_id=result.publication_id,
            page_format=result.page_format,
            page_count=result.page_count,
            panel_count=result.panel_count,
            bubble_count=result.bubble_count,
            publication_key=result.publication_key,
        )

    def export_on_demand(self, message: StageMessage, *, final_attempt: bool = False) -> None:
        """Render an API-requested export; only a failed Stage 10 may change on the job."""
        with stage_span(
            message.stage.value,
            workspace_id=message.workspace_id,
            project_id=message.project_id,
            job_id=message.job_id,
            attempt=0,
            carrier=trace_carrier(message),
        ):
            result = self.export_tracker.run_on_demand(
                message, partial(self._run_export, message), final_attempt=final_attempt
            )
        if result is None:
            return
        log_event(
            message,
            "on_demand_export_succeeded",
            exporter_id=result.exporter_id,
            export_id=result.export_id,
            target=result.target,
            artifact_count=result.artifact_count,
            export_key=result.export_key,
        )

    def _run_export(self, message: StageMessage, export_id: str) -> ExportStageResult:
        if self._publication_exporter is None:
            raise RuntimeError("PublicationExporterPort is not configured")
        return run_export_stage(
            message,
            storage=self._storage,
            exporter=self._publication_exporter,
            story_bucket=self._cfg.story_bucket,
            panel_bucket=self._cfg.panel_bucket,
            exports_bucket=self._cfg.exports_bucket,
            default_formats=self._cfg.exporter_formats,
            default_target=self._cfg.exporter_target,
            timeout_seconds=self._cfg.exporter_timeout_s,
            export_id=export_id,
        )

    def _export(self, job: Job, stage_run: StageRun, message: StageMessage) -> None:
        export_key, fingerprint, result = self.export_tracker.run_pipeline(
            message, partial(self._run_export, message)
        )
        stage_run.cache_key = result.cache_key if result else fingerprint
        stage_run.output_key = export_key
        self._succeed(job, stage_run, job_state=JobState.SUCCEEDED)
        summary: dict[str, Any] = {"reused": True}
        if result:
            summary = {
                "exporter_id": result.exporter_id,
                "export_id": result.export_id,
                "target": result.target,
                "page_count": result.page_count,
                "artifact_count": result.artifact_count,
                "total_bytes": result.total_bytes,
            }
        log_event(message, "stage_succeeded", export_key=export_key, **summary)
