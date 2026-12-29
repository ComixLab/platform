"""Shared bucket and guardrail settings passed into worker stage handlers."""

from __future__ import annotations

import dataclasses

from packages.core.domain import (
    DEFAULT_COMPOSER_DPI,
    DEFAULT_EXPORT_FORMATS,
    DEFAULT_EXPORT_TARGET,
    DEFAULT_EXPORTER_BACKEND,
    DEFAULT_EXPORTER_TIMEOUT_S,
    DEFAULT_PAGE_FORMAT,
    ExporterBackend,
    ExportFormat,
    ExportTarget,
    PageFormatPreset,
    StylePreset,
)


@dataclasses.dataclass(frozen=True)
class StageSettings:
    """Buckets and media guardrails shared by stage handlers."""

    source_bucket: str = "cxl-source-videos-dev"
    working_bucket: str = "cxl-working-media-dev"
    story_bucket: str = "cxl-story-documents-dev"
    panel_bucket: str = "cxl-panel-assets-dev"
    exports_bucket: str = "cxl-exports-dev"
    asr_language: str | None = None
    media_analyze_max_frames: int = 120
    min_duration_ms: int = 1_000
    max_duration_ms: int = 1_800_000
    max_dimension: int = 4096
    target_fps: int = 30
    page_planner_target_pages: int | None = None
    stylizer_style: StylePreset = "comic_ink"
    stylizer_max_dimension: int = 1600
    stylizer_timeout_s: float = 600.0
    composer_page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT
    composer_dpi: int = DEFAULT_COMPOSER_DPI
    exporter_formats: tuple[ExportFormat, ...] = DEFAULT_EXPORT_FORMATS
    exporter_target: ExportTarget = DEFAULT_EXPORT_TARGET
    exporter_backend: ExporterBackend = DEFAULT_EXPORTER_BACKEND
    exporter_timeout_s: float = float(DEFAULT_EXPORTER_TIMEOUT_S)
