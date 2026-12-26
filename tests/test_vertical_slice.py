"""Unit tests verifying Step 2 tenant isolation, multipart uploads, and worker stages."""

from __future__ import annotations

from pathlib import Path

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.worker.handlers import StageSettings
from apps.worker.runner import StageRunner
from packages.adapters.faster_whisper.adapter import StubTranscriptionAdapter
from packages.adapters.in_memory import InMemoryWorkflowAdapter
from packages.adapters.opencv_analysis.adapter import StubMediaAnalyzer
from packages.adapters.speaker_diarization.adapter import StubSpeakerDiarizer
from packages.core.domain import (
    CompletedPart,
    Job,
    JobState,
    MediaNormalizeOutput,
    MediaProbe,
    Project,
    StageMessage,
    StageName,
    StageRun,
    build_tenant_object_key,
)


class _FakeMediaProcessor:
    """Minimal MediaProcessorPort fake for vertical slice testing."""

    def probe(self, src_path: Path) -> MediaProbe:
        del src_path
        return MediaProbe(
            format_name="mov,mp4,m4a,3gp,3g2,mj2",
            video_codec="h264",
            width=1920,
            height=1080,
            duration_ms=10_000,
            fps=30.0,
            has_audio=True,
            rotation_deg=0,
        )

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        del src_path
        video_data = b"normalized-video-bytes"
        audio_data = b"normalized-audio-bytes"
        video_out.write_bytes(video_data)
        audio_out.write_bytes(audio_data)
        return MediaNormalizeOutput(
            video_bytes=len(video_data),
            audio_bytes=len(audio_data),
            normalized_fps=target_fps,
        )


def test_tenant_object_key_strips_traversal_and_prefixes_tenant() -> None:
    key = build_tenant_object_key("ws_123", "prj_456", "../evil/clip.mp4")
    assert key == "ws_123/prj_456/source/clip.mp4"


def test_multipart_upload_and_worker_vertical_slice() -> None:
    container = build_container(Settings(env="test"))
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)

    project = container.projects.create(
        Project(
            id="prj_1",
            workspace_id="ws_1",
            title="Test Comic",
            rights_attested=True,
            rights_attestation_version="2026-12-24",
        )
    )
    object_key = build_tenant_object_key(project.workspace_id, project.id, "sample.mp4")
    upload = container.storage.init_multipart_upload(
        bucket=container.settings.media_source_bucket,
        object_key=object_key,
        content_type="video/mp4",
        size_bytes=12 * 1024 * 1024,
        part_size_bytes=5 * 1024 * 1024,
    )
    assert len(upload.parts) == 3

    verified_bytes = container.storage.complete_multipart_upload(
        bucket=upload.bucket,
        object_key=upload.object_key,
        upload_id=upload.upload_id,
        parts=[
            CompletedPart(part_number=part.part_number, etag=f'"etag-{part.part_number}"')
            for part in upload.parts
        ],
    )
    assert verified_bytes == 12 * 1024 * 1024

    container.storage.put_bytes(
        bucket=container.settings.media_source_bucket,
        object_key=object_key,
        data=b"source-video-bytes",
    )

    job = container.jobs.create(
        Job(
            id="job_1",
            workspace_id="ws_1",
            project_id="prj_1",
            idempotency_key="idem_1",
            stages=[
                StageRun(StageName.VALIDATE),
                StageRun(StageName.NORMALIZE),
                StageRun(StageName.TRANSCRIBE),
                StageRun(StageName.ANALYZE),
                StageRun(StageName.IDENTIFY_SPEAKERS),
            ],
        )
    )
    container.workflow.enqueue_stage(
        StageMessage(
            job_id=job.id,
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            stage=StageName.VALIDATE,
            idempotency_key="job_1:validate",
            payload={"object_key": object_key},
        )
    )

    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=_FakeMediaProcessor(),
        settings=StageSettings(
            source_bucket=container.settings.media_source_bucket,
            working_bucket=container.settings.media_source_bucket,
            story_bucket="cxl-story-documents-dev",
        ),
        transcriber=StubTranscriptionAdapter(),
        analyzer=StubMediaAnalyzer(),
        diarizer=StubSpeakerDiarizer(),
    )
    while container.workflow.enqueued:
        runner.handle(container.workflow.enqueued.pop(0))

    finished = container.jobs.get(workspace_id="ws_1", job_id="job_1")
    assert finished is not None
    assert finished.state == JobState.WAITING_FOR_USER
    assert [stage.status for stage in finished.stages] == [
        JobState.SUCCEEDED,
        JobState.SUCCEEDED,
        JobState.SUCCEEDED,
        JobState.SUCCEEDED,
        JobState.WAITING_FOR_USER,
    ]
    assert finished.stages[0].attempt == 1
    assert finished.stages[1].attempt == 1
    assert finished.stages[2].attempt == 1
    assert finished.stages[3].attempt == 1
    transcript_key = "ws_1/prj_1/transcripts/job_1/transcript.v1.json"
    assert finished.stages[2].output_key == transcript_key
    assert ("cxl-story-documents-dev", transcript_key) in container.storage._objects
    analysis_key = "ws_1/prj_1/analysis/job_1/analysis.v1.json"
    assert finished.stages[3].output_key == analysis_key
    assert ("cxl-story-documents-dev", analysis_key) in container.storage._objects

    # Re-delivering a succeeded stage must be a no-op (idempotent).
    runner.handle(
        StageMessage(
            job_id=job.id,
            workspace_id=job.workspace_id,
            project_id=job.project_id,
            stage=StageName.VALIDATE,
            idempotency_key="job_1:validate",
            payload={"object_key": object_key},
        )
    )
    assert finished.stages[0].attempt == 1
