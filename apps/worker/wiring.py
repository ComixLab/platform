"""Composition root: build adapters, stage runner, and pool-to-stage routing from settings."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from apps.worker.config import WorkerSettings
from apps.worker.handlers import StageSettings
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryProjectRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.in_memory_exports import InMemoryExportRepository
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.core.domain import StageName
from packages.core.ports import (
    ExportRepositoryPort,
    JobRepositoryPort,
    MediaAnalysisPort,
    PagePlannerPort,
    PanelStylizerPort,
    ProjectRepositoryPort,
    PublicationComposerPort,
    PublicationExporterPort,
    QueueConsumerPort,
    SpeakerDiarizationPort,
    StoragePort,
    StoryBuilderPort,
    TranscriptionPort,
    WorkflowPort,
)


def stages_for_pool(pool: Literal["media", "ai", "render", "all"]) -> tuple[StageName, ...]:
    """Return ordered stage queues drained by the given worker pool."""
    if pool == "media":
        return (StageName.VALIDATE, StageName.NORMALIZE, StageName.ANALYZE, StageName.STYLIZE)
    if pool == "ai":
        return (
            StageName.TRANSCRIBE,
            StageName.IDENTIFY_SPEAKERS,
            StageName.BUILD_STORY,
            StageName.PLAN_PAGES,
        )
    if pool == "render":
        return (StageName.COMPOSE, StageName.EXPORT)
    return (
        StageName.VALIDATE,
        StageName.NORMALIZE,
        StageName.TRANSCRIBE,
        StageName.ANALYZE,
        StageName.IDENTIFY_SPEAKERS,
        StageName.BUILD_STORY,
        StageName.PLAN_PAGES,
        StageName.STYLIZE,
        StageName.COMPOSE,
        StageName.EXPORT,
    )


def _build_repositories(
    cfg: WorkerSettings,
) -> tuple[JobRepositoryPort, ProjectRepositoryPort, ExportRepositoryPort]:
    """Construct job, project and export repository adapters from worker settings."""
    if cfg.repository_backend == "postgres":
        from sqlalchemy.orm import sessionmaker

        from packages.adapters.postgres import (
            PostgresExportRepository,
            PostgresJobRepository,
            PostgresProjectRepository,
            create_db_engine,
        )

        engine = create_db_engine(cfg.database_url.get_secret_value())
        session_factory = sessionmaker(bind=engine)
        return (
            PostgresJobRepository(session_factory),
            PostgresProjectRepository(session_factory),
            PostgresExportRepository(session_factory),
        )
    return InMemoryJobRepository(), InMemoryProjectRepository(), InMemoryExportRepository()


def _build_storage(cfg: WorkerSettings) -> StoragePort:
    """Construct object storage adapter from worker settings."""
    if cfg.storage_backend == "r2":
        from packages.adapters.r2 import CloudflareR2StorageAdapter

        return CloudflareR2StorageAdapter(
            endpoint_url=cfg.storage_r2_endpoint_url,
            access_key_id=cfg.storage_r2_access_key_id.get_secret_value(),
            secret_access_key=cfg.storage_r2_secret_access_key.get_secret_value(),
        )
    return InMemoryStorageAdapter()


def _build_workflow(cfg: WorkerSettings) -> tuple[WorkflowPort, QueueConsumerPort]:
    """Construct workflow queue adapter from worker settings."""
    if cfg.workflow_backend == "azure_queue":
        from packages.adapters.azure_queue import AzureStorageQueueWorkflowAdapter

        adapter = AzureStorageQueueWorkflowAdapter(account_url=cfg.workflow_azure_queue_account_url)
        return adapter, adapter
    in_memory = InMemoryWorkflowAdapter()
    return in_memory, in_memory


def _build_transcriber(cfg: WorkerSettings) -> TranscriptionPort:
    """Construct ASR transcription adapter from worker settings."""
    if cfg.asr_backend == "stub":
        from packages.adapters.faster_whisper.adapter import StubTranscriptionAdapter

        return StubTranscriptionAdapter()

    from packages.adapters.faster_whisper.adapter import FasterWhisperAdapter

    return FasterWhisperAdapter(
        model_name=cfg.asr_model,
        model_id=cfg.asr_model_id or None,
        device=cfg.asr_device,
        compute_type=cfg.asr_compute_type,
        timeout_s=cfg.asr_timeout_s,
    )


def _build_analyzer(cfg: WorkerSettings) -> MediaAnalysisPort:
    """Construct Stage 4 media analysis adapter from worker settings."""
    if cfg.media_analyze_backend == "stub":
        from packages.adapters.opencv_analysis.adapter import StubMediaAnalyzer

        return StubMediaAnalyzer()

    from packages.adapters.opencv_analysis.adapter import OpenCVMediaAnalyzer, build_face_detector

    detector = build_face_detector(
        cfg.face_detector,
        model_path=Path(cfg.face_model_path) if cfg.face_model_path else None,
        model_id=cfg.face_model_id or None,
    )
    return OpenCVMediaAnalyzer(face_detector=detector, timeout_seconds=cfg.media_analyze_timeout_s)


def _build_diarizer(cfg: WorkerSettings) -> SpeakerDiarizationPort:
    """Construct Stage 5 speaker diarization adapter from worker settings."""
    from packages.adapters.speaker_diarization.adapter import build_diarizer

    return build_diarizer(
        cfg.diarizer_backend,
        pause_threshold_ms=cfg.diarizer_pause_threshold_ms,
        max_speakers=cfg.diarizer_max_speakers,
    )


def _build_story_builder(cfg: WorkerSettings) -> StoryBuilderPort:
    """Construct Stage 6 story builder adapter from worker settings."""
    from packages.adapters.story_builder.adapter import build_story_builder

    return build_story_builder(
        cfg.story_builder_backend,
        scene_pause_ms=cfg.story_scene_pause_ms,
        max_frames_per_beat=cfg.story_max_frames_per_beat,
    )


def _build_page_planner(cfg: WorkerSettings) -> PagePlannerPort:
    """Construct Stage 7 page planner adapter from worker settings."""
    from packages.adapters.page_planner.adapter import build_page_planner

    return build_page_planner(
        cfg.page_planner_backend,
        max_panels_per_page=cfg.page_planner_max_panels_per_page,
        max_bubble_chars=cfg.page_planner_max_bubble_chars,
    )


def _build_stylizer(cfg: WorkerSettings) -> PanelStylizerPort:
    """Construct Stage 8 panel stylizer adapter from worker settings."""
    from packages.adapters.panel_stylizer.adapter import build_panel_stylizer

    return build_panel_stylizer(
        cfg.stylizer_backend,
        timeout_seconds=cfg.stylizer_timeout_s,
    )


def _build_publication_composer(cfg: WorkerSettings) -> PublicationComposerPort:
    """Construct Stage 9 publication composer adapter from worker settings."""
    from packages.adapters.publication_composer.adapter import build_publication_composer

    return build_publication_composer(
        cfg.composer_backend,
        page_format=cfg.composer_page_format,
        dpi=cfg.composer_dpi,
    )


def _build_publication_exporter(cfg: WorkerSettings) -> PublicationExporterPort:
    """Construct Stage 10 publication exporter adapter from worker settings."""
    from packages.adapters.publication_exporter.adapter import build_publication_exporter

    return build_publication_exporter(
        cfg.exporter_backend,
        timeout_seconds=float(cfg.exporter_timeout_s),
        font_dirs=tuple(Path(d) for d in cfg.exporter_font_dirs.split(os.pathsep) if d),
        chromium_executable_path=cfg.exporter_chromium_path or None,
    )


def _stage_settings(cfg: WorkerSettings) -> StageSettings:
    return StageSettings(
        source_bucket=cfg.media_source_bucket,
        working_bucket=cfg.media_working_bucket,
        story_bucket=cfg.media_story_bucket,
        panel_bucket=cfg.media_panel_bucket,
        exports_bucket=cfg.media_exports_bucket,
        asr_language=cfg.asr_language or None,
        min_duration_ms=cfg.media_min_duration_ms,
        max_duration_ms=cfg.media_max_duration_ms,
        max_dimension=cfg.media_max_dimension,
        target_fps=cfg.media_target_fps,
        media_analyze_max_frames=cfg.media_analyze_max_frames,
        page_planner_target_pages=cfg.page_planner_target_pages or None,
        stylizer_style=cfg.stylizer_style,
        stylizer_max_dimension=cfg.stylizer_max_dimension,
        stylizer_timeout_s=float(cfg.stylizer_timeout_s),
        composer_page_format=cfg.composer_page_format,
        composer_dpi=cfg.composer_dpi,
        exporter_target=cfg.exporter_target,
        exporter_backend=cfg.exporter_backend,
        exporter_timeout_s=float(cfg.exporter_timeout_s),
    )


def build_runner(cfg: WorkerSettings) -> tuple[StageRunner, QueueConsumerPort]:
    """Wire adapters for the configured pool; only build heavy adapters the pool needs."""
    stages = stages_for_pool(cfg.worker_pool)
    jobs, projects, exports = _build_repositories(cfg)
    workflow, consumer = _build_workflow(cfg)
    composer = _build_publication_composer(cfg) if StageName.COMPOSE in stages else None
    exporter = _build_publication_exporter(cfg) if StageName.EXPORT in stages else None
    runner = StageRunner(
        jobs=jobs,
        projects=projects,
        exports=exports,
        workflow=workflow,
        storage=_build_storage(cfg),
        media=FFmpegMediaAdapter(
            probe_timeout_s=cfg.media_probe_timeout_s,
            normalize_timeout_s=cfg.media_normalize_timeout_s,
        ),
        transcriber=_build_transcriber(cfg) if StageName.TRANSCRIBE in stages else None,
        analyzer=_build_analyzer(cfg) if StageName.ANALYZE in stages else None,
        diarizer=_build_diarizer(cfg) if StageName.IDENTIFY_SPEAKERS in stages else None,
        story_builder=_build_story_builder(cfg) if StageName.BUILD_STORY in stages else None,
        page_planner=_build_page_planner(cfg) if StageName.PLAN_PAGES in stages else None,
        stylizer=_build_stylizer(cfg) if StageName.STYLIZE in stages else None,
        publication_composer=composer,
        publication_exporter=exporter,
        settings=_stage_settings(cfg),
    )
    return runner, consumer
