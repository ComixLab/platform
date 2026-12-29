from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.core.domain.export import (
    DEFAULT_EXPORT_TARGET,
    DEFAULT_EXPORTER_BACKEND,
    DEFAULT_EXPORTER_TIMEOUT_S,
    ExporterBackend,
    ExportTarget,
)
from packages.core.domain.page_plan import (
    DEFAULT_MAX_BUBBLE_CHARS,
    DEFAULT_MAX_PANELS_PER_PAGE,
    MAX_BUBBLE_CHARS_LIMIT,
    MAX_PANELS_PER_PAGE_LIMIT,
    MIN_BUBBLE_CHARS,
)
from packages.core.domain.publication import DEFAULT_COMPOSER_DPI, DEFAULT_PAGE_FORMAT
from packages.core.domain.story import DEFAULT_MAX_FRAMES_PER_BEAT, DEFAULT_SCENE_PAUSE_MS

DEFAULT_EXPORTER_FONT_DIRS = "/usr/share/fonts:/usr/share/fonts-comic-neue:/opt/fonts"


class WorkerSettings(BaseSettings):
    """Runtime settings for the ComixLab media worker."""

    model_config = SettingsConfigDict(env_prefix="COMIXLAB_", extra="ignore")

    env: str = "local"
    repository_backend: Literal["in_memory", "postgres"] = "in_memory"
    database_url: SecretStr = SecretStr("")
    storage_backend: Literal["in_memory", "r2"] = "in_memory"
    storage_r2_endpoint_url: str = ""
    storage_r2_access_key_id: SecretStr = SecretStr("")
    storage_r2_secret_access_key: SecretStr = SecretStr("")
    workflow_backend: Literal["in_memory", "azure_queue"] = "in_memory"
    workflow_azure_queue_account_url: str = ""
    worker_pool: Literal["media", "ai", "render", "all"] = "media"
    media_source_bucket: str = "cxl-source-videos-dev"
    media_working_bucket: str = "cxl-working-media-dev"
    media_story_bucket: str = "cxl-story-documents-dev"
    media_panel_bucket: str = "cxl-panel-assets-dev"
    media_exports_bucket: str = "cxl-exports-dev"
    media_min_duration_ms: int = 1_000
    media_max_duration_ms: int = 1_800_000  # 30 minutes max guardrail
    media_max_dimension: int = 4096
    media_target_fps: int = 30
    media_probe_timeout_s: int = 30
    media_normalize_timeout_s: int = 900
    media_analyze_backend: Literal["stub", "opencv"] = "opencv"
    media_analyze_timeout_s: int = 600
    media_analyze_max_frames: int = 120
    face_detector: Literal["yunet", "haar", "none"] = "yunet"
    face_model_path: str = ""
    face_model_id: str = ""
    asr_backend: Literal["stub", "faster_whisper"] = "faster_whisper"
    asr_model: str = "small"
    asr_model_id: str = ""  # provenance label recorded in transcripts; defaults to asr_model
    asr_device: str = "cpu"
    asr_compute_type: str = "int8"
    asr_language: str = ""
    asr_timeout_s: int = 900
    diarizer_backend: Literal["stub", "single_speaker", "pause_heuristic"] = "pause_heuristic"
    diarizer_pause_threshold_ms: int = Field(default=1200, ge=0)
    diarizer_max_speakers: int = Field(default=2, ge=1)
    story_builder_backend: Literal["stub", "single_scene", "heuristic"] = "heuristic"
    story_scene_pause_ms: int = Field(default=DEFAULT_SCENE_PAUSE_MS, ge=0)
    story_max_frames_per_beat: int = Field(default=DEFAULT_MAX_FRAMES_PER_BEAT, ge=0)
    page_planner_backend: Literal["stub", "single_page", "heuristic"] = "heuristic"
    # 0 means "no target": env vars cannot carry None, so wiring maps 0 to None.
    page_planner_target_pages: int = Field(default=0, ge=0)
    page_planner_max_panels_per_page: int = Field(
        default=DEFAULT_MAX_PANELS_PER_PAGE, ge=1, le=MAX_PANELS_PER_PAGE_LIMIT
    )
    page_planner_max_bubble_chars: int = Field(
        default=DEFAULT_MAX_BUBBLE_CHARS, ge=MIN_BUBBLE_CHARS, le=MAX_BUBBLE_CHARS_LIMIT
    )
    stylizer_backend: Literal["stub", "opencv"] = "opencv"
    stylizer_style: Literal["comic_ink", "halftone_pop", "clean"] = "comic_ink"
    stylizer_max_dimension: int = Field(default=1600, ge=256, le=4096)
    stylizer_timeout_s: int = Field(default=600, ge=10)
    composer_backend: Literal["stub", "comic"] = "comic"
    composer_page_format: Literal["a4_portrait", "us_comic", "square", "webtoon_strip"] = (
        DEFAULT_PAGE_FORMAT
    )
    composer_dpi: int = Field(default=DEFAULT_COMPOSER_DPI, ge=72, le=600)
    # Default stub: only the render image (Dockerfile.render) ships Playwright, Chromium and fonts.
    exporter_backend: ExporterBackend = DEFAULT_EXPORTER_BACKEND
    exporter_target: ExportTarget = DEFAULT_EXPORT_TARGET
    # os.pathsep-separated directories searched for the comic fonts embedded in exports.
    exporter_font_dirs: str = DEFAULT_EXPORTER_FONT_DIRS
    exporter_chromium_path: str = ""  # empty = Playwright's bundled Chromium
    exporter_timeout_s: int = Field(default=DEFAULT_EXPORTER_TIMEOUT_S, ge=10)
    worker_max_messages_per_run: int = 10
    worker_max_dequeue_count: int = 3
    worker_visibility_timeout_seconds: int = 2100
    worker_retry_delay_seconds: int = 60
    obs_service_name: str = ""  # empty means comixlab-worker-<pool>
    obs_log_level: str = "INFO"
    obs_log_json: bool = True
    obs_sentry_dsn: SecretStr = SecretStr("")
    obs_sentry_traces_sample_rate: float = 0.1
    obs_otel_otlp_endpoint: str = ""
    obs_otel_otlp_headers: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _default_service_name_to_pool(self) -> WorkerSettings:
        """Name telemetry after the pool so media and AI workers are distinct services."""
        if not self.obs_service_name:
            self.obs_service_name = f"comixlab-worker-{self.worker_pool}"
        return self

    @model_validator(mode="after")
    def _validate_visibility_timeout(self) -> WorkerSettings:
        min_required = (
            max(
                self.media_probe_timeout_s + (2 * self.media_normalize_timeout_s),
                self.media_analyze_timeout_s,
                self.asr_timeout_s,
                self.stylizer_timeout_s,
                self.exporter_timeout_s,
            )
            + 60
        )
        if self.worker_visibility_timeout_seconds < min_required:
            raise ValueError(
                "worker_visibility_timeout_seconds "
                f"({self.worker_visibility_timeout_seconds}) must be >= "
                f"{min_required} (max(media_probe_timeout_s + 2 * media_normalize_timeout_s, "
                "media_analyze_timeout_s, asr_timeout_s, stylizer_timeout_s, "
                "exporter_timeout_s) + 60)"
            )
        return self
