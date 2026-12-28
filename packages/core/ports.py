"""Hexagonal Port interfaces implemented by packages/adapters/*."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from packages.core.domain import (
    AuthPrincipal,
    CompletedPart,
    Job,
    JobState,
    MediaAnalysisDocument,
    MediaAnalysisResult,
    MediaNormalizeOutput,
    MediaProbe,
    MultipartUploadInit,
    NormalizedRect,
    PageFormatPreset,
    PagePlanDocument,
    PagePlanResult,
    Project,
    PublicationComposeResult,
    QueuedStageMessage,
    QueueReceipt,
    SourceAsset,
    SpeakerDiarizationResult,
    SpeakerDocument,
    StageMessage,
    StageName,
    StoryBuildResult,
    StoryDocument,
    StorySignals,
    StylePreset,
    StylizedPanelAsset,
    StylizedPanelsDocument,
    TranscriptDocument,
    TranscriptResult,
)


class AuthProviderPort(Protocol):
    """Authentication provider port for bearer token verification."""

    def verify_bearer_token(self, token: str) -> AuthPrincipal: ...


class StoragePort(Protocol):
    """Object storage port (Dev: Cloudflare R2 / MinIO S3 API)."""

    def init_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        content_type: str,
        size_bytes: int,
        part_size_bytes: int,
    ) -> MultipartUploadInit: ...

    def complete_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> int: ...

    def abort_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
    ) -> None: ...

    def download_file(self, *, bucket: str, object_key: str, dest_path: Path) -> int: ...

    def upload_file(
        self, *, bucket: str, object_key: str, src_path: Path, content_type: str
    ) -> int: ...


class WorkflowPort(Protocol):
    """Pipeline orchestration port (Dev: Azure Storage Queues | Prod: Temporal)."""

    def enqueue_stage(self, message: StageMessage) -> None: ...


class ProjectRepositoryPort(Protocol):
    """Tenant-scoped repository: every query MUST filter by workspace_id."""

    def create(self, project: Project) -> Project: ...

    def get(self, *, workspace_id: str, project_id: str) -> Project | None: ...

    def save_asset(self, asset: SourceAsset) -> SourceAsset: ...

    def get_latest_asset(self, *, workspace_id: str, project_id: str) -> SourceAsset | None:
        """Return the most recently uploaded source asset for the project, if any."""
        ...


class JobRepositoryPort(Protocol):
    """Tenant-scoped repository: every query MUST filter by workspace_id."""

    def create(self, job: Job) -> Job: ...

    def get(self, *, workspace_id: str, job_id: str) -> Job | None: ...

    def get_by_idempotency_key(
        self, *, workspace_id: str, project_id: str, idempotency_key: str
    ) -> Job | None: ...

    def save(self, job: Job) -> Job: ...

    def transition_waiting_stage(
        self,
        *,
        workspace_id: str,
        job_id: str,
        stage: StageName,
        new_stage_status: JobState,
        new_job_state: JobState,
        new_output_key: str | None = None,
    ) -> Job | None:
        """Atomically transition a WAITING_FOR_USER stage under a lock, or return None."""
        ...

    def revert_stage_to_waiting(
        self,
        *,
        workspace_id: str,
        job_id: str,
        stage: StageName,
        expected_output_key: str,
        previous_output_key: str,
    ) -> Job | None:
        """Revert a claimed stage back to WAITING_FOR_USER when enqueue fails."""
        ...



class QueueConsumerPort(Protocol):
    """Queue consumer port for receiving and acknowledging pipeline stage messages."""

    def receive_messages(
        self,
        stage: StageName,
        *,
        max_messages: int = 1,
        visibility_timeout: int = 300,
    ) -> list[QueuedStageMessage]: ...

    def delete_message(self, stage: StageName, receipt: QueueReceipt) -> None: ...

    def set_retry_delay(self, stage: StageName, receipt: QueueReceipt, delay_seconds: int) -> None:
        """Make a failed message visible again after delay_seconds (not the full lease)."""
        ...

    def approximate_depth(self, stage: StageName) -> int:
        """Approximate number of messages waiting in the stage queue (backlog gauge)."""
        ...


class MediaProcessorPort(Protocol):
    """Media inspection and normalization port backed by FFmpeg/FFprobe."""

    def probe(self, src_path: Path) -> MediaProbe: ...

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput: ...


class TranscriptionPort(Protocol):
    """Speech-to-text transcription port returning word-level timestamps."""

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
    ) -> TranscriptResult: ...


class MediaAnalysisPort(Protocol):
    """Video visual analysis port extracting shot boundaries, candidate frames, and faces."""

    def analyze(
        self,
        video_path: Path,
        frames_dir: Path,
        *,
        max_frames: int = 120,
    ) -> MediaAnalysisResult: ...


class SpeakerDiarizationPort(Protocol):
    """Speaker diarization port grouping transcript segments into speaker clusters."""

    def diarize(
        self,
        *,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument | None = None,
        audio_path: Path | None = None,
        character_notes: str | None = None,
    ) -> SpeakerDiarizationResult: ...


class StoryBuilderPort(Protocol):
    """Story builder port assembling a format-neutral StoryDocument v1.0."""

    def build(
        self,
        *,
        source_id: str,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument,
        speakers: SpeakerDocument,
        signals: StorySignals | None = None,
    ) -> StoryBuildResult: ...


class PagePlannerPort(Protocol):
    """Page planner port selecting panels, condensing bubbles, and planning comic layouts."""

    def plan(
        self,
        *,
        job_id: str,
        workspace_id: str,
        project_id: str,
        story_key: str,
        analysis_key: str,
        story: StoryDocument,
        analysis: MediaAnalysisDocument,
        target_pages: int | None = None,
    ) -> PagePlanResult: ...


class PanelStylizerPort(Protocol):
    """Panel stylizer port applying smart crops and comic filters to candidate frames."""

    @property
    def stylizer_id(self) -> str: ...

    def stylize_panel(
        self,
        *,
        panel_id: str,
        src_path: Path | None,
        dest_path: Path,
        crop_box: NormalizedRect,
        style_preset: StylePreset = "comic_ink",
        max_dimension: int = 1600,
        timeout_seconds: float | None = None,
    ) -> StylizedPanelAsset: ...


class PublicationComposerPort(Protocol):
    """Publication composer port fusing Stage 7 page plans and Stage 8 stylized panels."""

    @property
    def composer_id(self) -> str: ...

    def compose(
        self,
        *,
        job_id: str,
        workspace_id: str,
        project_id: str,
        page_plan_key: str,
        stylized_key: str,
        cache_key: str,
        panel_bucket: str,
        page_plan: PagePlanDocument,
        stylized: StylizedPanelsDocument,
        page_format: PageFormatPreset | None = None,
        dpi: int | None = None,
    ) -> PublicationComposeResult: ...
