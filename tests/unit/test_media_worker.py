"""Unit tests for Media Worker Stages 1-2 and the FFmpeg adapter."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from apps.worker.config import WorkerSettings
from apps.worker.drain import drain_media_queues
from apps.worker.handlers import StageSettings
from apps.worker.runner import TERMINAL_STAGE, StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import (
    build_normalize_audio_cmd,
    build_normalize_video_cmd,
    parse_ffprobe_json,
)
from packages.core.domain import (
    Job,
    JobState,
    MediaNormalizeOutput,
    MediaProbe,
    QueuedStageMessage,
    StageMessage,
    StageName,
    StageRun,
)
from packages.core.errors import MediaInputError, MediaProcessingError, PermanentStageError

SOURCE_BUCKET = "cxl-source-videos-dev"
WORKING_BUCKET = "cxl-working-media-dev"
WORKSPACE_ID = "ws_1"
PROJECT_ID = "prj_1"
JOB_ID = "job_1"
SOURCE_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/source/clip.mp4"


class _FakeMediaProcessor:
    """Lightweight MediaProcessorPort test double."""

    def __init__(self, probe_result: MediaProbe) -> None:
        self._probe_result = probe_result
        self.probe_calls: list[Path] = []
        self.normalize_calls: list[tuple[Path, Path, Path, int]] = []

    def probe(self, src_path: Path) -> MediaProbe:
        self.probe_calls.append(src_path)
        return self._probe_result

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        self.normalize_calls.append((src_path, video_out, audio_out, target_fps))
        video_data = b"normalized-video-bytes"
        audio_data = b"normalized-audio-bytes"
        video_out.write_bytes(video_data)
        audio_out.write_bytes(audio_data)
        return MediaNormalizeOutput(
            video_bytes=len(video_data),
            audio_bytes=len(audio_data),
            normalized_fps=target_fps,
        )


def _valid_probe(
    *,
    duration_ms: int = 10_000,
    video_codec: str | None = "h264",
) -> MediaProbe:
    return MediaProbe(
        format_name="mov,mp4,m4a,3gp,3g2,mj2",
        video_codec=video_codec,
        width=1920,
        height=1080,
        duration_ms=duration_ms,
        fps=30.0,
        has_audio=True,
        rotation_deg=0,
    )


def _seed_job(jobs: InMemoryJobRepository) -> Job:
    job = Job(
        id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        idempotency_key=f"{JOB_ID}:init",
        state=JobState.QUEUED,
        stages=[],
    )
    jobs.create(job)
    return job


def _make_message(stage: StageName, object_key: str = SOURCE_KEY) -> StageMessage:
    return StageMessage(
        job_id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        stage=stage,
        idempotency_key=f"{JOB_ID}:{stage.value}",
        payload={"object_key": object_key},
    )


def test_validate_stage_happy_path() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe())

    raw_bytes = b"fake-source-mp4-data"
    expected_hash = hashlib.sha256(raw_bytes).hexdigest()
    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=raw_bytes)
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    runner.handle(_make_message(StageName.VALIDATE))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    stage = next(s for s in updated.stages if s.stage == StageName.VALIDATE)
    assert stage.status == JobState.SUCCEEDED
    assert stage.cache_key == expected_hash
    assert stage.output_key == SOURCE_KEY
    assert len(media.probe_calls) == 1
    assert len(workflow.enqueued) == 1
    assert workflow.enqueued[0].stage == StageName.NORMALIZE
    assert workflow.enqueued[0].payload["object_key"] == SOURCE_KEY


def test_validate_stage_rejects_duration_over_30_minutes() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe(duration_ms=1_800_001))

    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"long-video")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    with pytest.raises(PermanentStageError, match="Duration"):
        runner.handle(_make_message(StageName.VALIDATE))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.FAILED
    stage = next(s for s in updated.stages if s.stage == StageName.VALIDATE)
    assert stage.status == JobState.FAILED
    assert workflow.enqueued == []


@pytest.mark.parametrize("bad_codec", [None, "mpeg2video"])
def test_validate_stage_rejects_missing_or_disallowed_codec(bad_codec: str | None) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe(video_codec=bad_codec))

    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"bad-codec-video")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    with pytest.raises(PermanentStageError, match="codec"):
        runner.handle(_make_message(StageName.VALIDATE))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.FAILED
    stage = next(s for s in updated.stages if s.stage == StageName.VALIDATE)
    assert stage.status == JobState.FAILED
    assert workflow.enqueued == []


def test_validate_stage_rejects_cross_tenant_object_key() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe())

    _seed_job(jobs)
    spoofed_key = "other_ws/prj_1/source/clip.mp4"

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    with pytest.raises(PermanentStageError, match="unauthorized object_key"):
        runner.handle(_make_message(StageName.VALIDATE, object_key=spoofed_key))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.FAILED
    stage = next(s for s in updated.stages if s.stage == StageName.VALIDATE)
    assert stage.status == JobState.FAILED
    assert media.probe_calls == []


def test_normalize_stage_uploads_working_artifacts_and_marks_job_succeeded() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe())

    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"source-video")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    runner.handle(_make_message(StageName.NORMALIZE))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING
    stage = next(s for s in updated.stages if s.stage == StageName.NORMALIZE)
    assert stage.status == JobState.SUCCEEDED

    prefix = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/"
    video_key = f"{prefix}video_normalized.mp4"
    audio_key = f"{prefix}audio_16k.wav"
    assert (WORKING_BUCKET, video_key) in storage._objects
    assert (WORKING_BUCKET, audio_key) in storage._objects
    assert stage.output_key == video_key
    assert len(workflow.enqueued) == 1
    assert workflow.enqueued[0].stage == StageName.TRANSCRIBE
    assert workflow.enqueued[0].payload["audio_track_key"] == audio_key


def test_stage_runner_idempotency_skips_succeeded_validate_stage() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe())

    job = Job(
        id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        idempotency_key=f"{JOB_ID}:init",
        state=JobState.RUNNING,
        stages=[StageRun(stage=StageName.VALIDATE, status=JobState.SUCCEEDED, attempt=1)],
    )
    jobs.create(job)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    runner.handle(_make_message(StageName.VALIDATE))

    assert media.probe_calls == []
    assert workflow.enqueued == []


def test_drain_media_queues_runs_validate_then_normalize_and_deletes_messages() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FakeMediaProcessor(_valid_probe())

    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"source-video")
    _seed_job(jobs)
    workflow.enqueue_stage(_make_message(StageName.VALIDATE))

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    processed = drain_media_queues(runner=runner, consumer=workflow, max_messages=10)

    assert processed == 2
    assert len(workflow.deleted_receipts) == 2
    assert workflow.deleted_receipts[0][0] == StageName.VALIDATE
    assert workflow.deleted_receipts[1][0] == StageName.NORMALIZE
    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING
    transcribe_msgs = [m for m in workflow.enqueued if m.stage == StageName.TRANSCRIBE]
    assert len(transcribe_msgs) == 1
    expected_audio = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/audio_16k.wav"
    assert transcribe_msgs[0].payload["audio_track_key"] == expected_audio


def test_parse_ffprobe_json_valid_with_rotation_tag() -> None:
    payload = {
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "12.5"},
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "r_frame_rate": "30000/1001",
                "tags": {"rotate": "90"},
            },
            {"codec_type": "audio", "codec_name": "aac"},
        ],
    }
    probe = parse_ffprobe_json(json.dumps(payload))
    assert probe.video_codec == "h264"
    assert probe.width == 1920
    assert probe.height == 1080
    assert probe.duration_ms == 12_500
    assert probe.has_audio is True
    assert probe.rotation_deg == 90


def test_parse_ffprobe_json_invalid_raises_media_processing_error() -> None:
    with pytest.raises(MediaProcessingError):
        parse_ffprobe_json("{not-valid-json")


def test_build_normalize_video_cmd() -> None:
    src = Path("/tmp/in.mp4")
    out = Path("/tmp/out.mp4")
    cmd = build_normalize_video_cmd(src, out, target_fps=24)
    assert cmd[0] == "ffmpeg"
    assert str(src) in cmd
    assert str(out) in cmd
    assert "-c:v" in cmd
    assert "libx264" in cmd
    assert "-fps_mode" in cmd
    assert "cfr" in cmd
    assert "24" in cmd
    proto_idx = cmd.index("-protocol_whitelist")
    assert cmd[proto_idx + 1] == "file,pipe"
    assert proto_idx < cmd.index("-i")


def test_build_normalize_audio_cmd() -> None:
    src = Path("/tmp/in.mp4")
    out = Path("/tmp/out.wav")
    cmd = build_normalize_audio_cmd(src, out)
    assert cmd[0] == "ffmpeg"
    assert str(src) in cmd
    assert str(out) in cmd
    assert "-ac" in cmd
    assert "1" in cmd
    assert "-ar" in cmd
    assert "16000" in cmd
    assert "pcm_s16le" in cmd


def test_worker_settings_rejects_short_visibility_timeout() -> None:
    with pytest.raises(ValueError):
        WorkerSettings(
            media_probe_timeout_s=30,
            media_normalize_timeout_s=120,
            worker_visibility_timeout_seconds=329,
        )


def test_drain_media_queues_deletes_after_max_dequeue_count() -> None:
    class _FailingMediaProcessor(_FakeMediaProcessor):
        def probe(self, src_path: Path) -> MediaProbe:
            raise RuntimeError("transient ffmpeg failure")

    class _FakeConsumer:
        def __init__(self, dequeue_count: int) -> None:
            self._dequeue_count = dequeue_count
            self.deleted: list[tuple[StageName, str]] = []
            self.delayed: list[int] = []

        def receive_messages(
            self,
            stage: StageName,
            *,
            max_messages: int,
            visibility_timeout: int,
        ) -> list[QueuedStageMessage]:
            if stage != StageName.VALIDATE or self.deleted:
                return []
            return [
                QueuedStageMessage(
                    message=_make_message(StageName.VALIDATE),
                    receipt="rcpt-1",
                    dequeue_count=self._dequeue_count,
                )
            ]

        def delete_message(self, stage: StageName, receipt: str) -> None:
            self.deleted.append((stage, receipt))

        def set_retry_delay(self, stage: StageName, receipt: str, delay_seconds: int) -> None:
            self.delayed.append(delay_seconds)

    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    media = _FailingMediaProcessor(_valid_probe())

    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"source-video")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    consumer = _FakeConsumer(dequeue_count=3)
    processed = drain_media_queues(
        runner=runner,
        consumer=consumer,
        max_messages=10,
        max_dequeue_count=3,
    )

    assert processed == 1
    assert consumer.deleted == [(StageName.VALIDATE, "rcpt-1")]
    assert consumer.delayed == []
    job = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.FAILED


class _OneShotConsumer:
    """Delivers one message once; records acks and retry delays."""

    def __init__(self, message: StageMessage, dequeue_count: int) -> None:
        self._pending = [QueuedStageMessage(message, "rcpt-1", dequeue_count)]
        self.deleted: list[str] = []
        self.delayed: list[int] = []

    def receive_messages(
        self, stage: StageName, *, max_messages: int, visibility_timeout: int
    ) -> list[QueuedStageMessage]:
        assert max_messages == 1
        if stage != StageName.VALIDATE:
            return []
        batch, self._pending = self._pending, []
        return batch

    def delete_message(self, stage: StageName, receipt: str) -> None:
        self.deleted.append(receipt)

    def set_retry_delay(self, stage: StageName, receipt: str, delay_seconds: int) -> None:
        self.delayed.append(delay_seconds)


class _RaisingMedia(_FakeMediaProcessor):
    def __init__(self, exc: Exception) -> None:
        super().__init__(_valid_probe())
        self._exc = exc

    def probe(self, src_path: Path) -> MediaProbe:
        raise self._exc


def _runner_with(media: _FakeMediaProcessor) -> tuple[StageRunner, InMemoryJobRepository]:
    jobs = InMemoryJobRepository()
    storage = InMemoryStorageAdapter()
    storage.put_bytes(bucket=SOURCE_BUCKET, object_key=SOURCE_KEY, data=b"source-video")
    _seed_job(jobs)
    runner = StageRunner(
        jobs=jobs,
        workflow=InMemoryWorkflowAdapter(),
        storage=storage,
        media=media,
        settings=StageSettings(source_bucket=SOURCE_BUCKET, working_bucket=WORKING_BUCKET),
    )
    return runner, jobs


def _job(jobs: InMemoryJobRepository) -> Job:
    job = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert job is not None
    return job


def test_transient_failure_keeps_job_running_and_delays_retry() -> None:
    runner, jobs = _runner_with(_RaisingMedia(MediaProcessingError("timed out")))
    consumer = _OneShotConsumer(_make_message(StageName.VALIDATE), dequeue_count=1)
    drain_media_queues(runner=runner, consumer=consumer, retry_delay_seconds=45)
    assert consumer.deleted == []
    assert consumer.delayed == [45]
    assert _job(jobs).state == JobState.RUNNING


def test_corrupt_media_is_permanent_and_fails_job_immediately() -> None:
    runner, jobs = _runner_with(_RaisingMedia(MediaInputError("moov atom not found")))
    consumer = _OneShotConsumer(_make_message(StageName.VALIDATE), dequeue_count=1)
    drain_media_queues(runner=runner, consumer=consumer)
    assert consumer.deleted == ["rcpt-1"]
    assert _job(jobs).state == JobState.FAILED


def test_dequeue_overflow_fails_job_without_running_stage() -> None:
    runner, jobs = _runner_with(_RaisingMedia(AssertionError("must not run")))
    consumer = _OneShotConsumer(_make_message(StageName.VALIDATE), dequeue_count=4)
    drain_media_queues(runner=runner, consumer=consumer, max_dequeue_count=3)
    assert consumer.deleted == ["rcpt-1"]
    assert _job(jobs).state == JobState.FAILED


def test_cancelled_job_is_not_revived() -> None:
    runner, jobs = _runner_with(_FakeMediaProcessor(_valid_probe()))
    job = _job(jobs)
    job.state = JobState.CANCELLED
    jobs.save(job)
    runner.handle(_make_message(StageName.VALIDATE))
    assert _job(jobs).state == JobState.CANCELLED


def test_replay_of_succeeded_terminal_stage_heals_job_state() -> None:
    runner, jobs = _runner_with(_FakeMediaProcessor(_valid_probe()))
    job = _job(jobs)
    job.state = JobState.RUNNING
    job.stages.append(StageRun(stage=TERMINAL_STAGE, status=JobState.SUCCEEDED))
    jobs.save(job)
    runner.handle(_make_message(TERMINAL_STAGE))
    assert _job(jobs).state == JobState.SUCCEEDED


def test_unexpected_lookup_error_in_stage_is_retried_not_deleted() -> None:
    runner, jobs = _runner_with(_RaisingMedia(KeyError("boom")))
    consumer = _OneShotConsumer(_make_message(StageName.VALIDATE), dequeue_count=1)
    drain_media_queues(runner=runner, consumer=consumer)
    assert consumer.deleted == []
    assert consumer.delayed == [60]
    assert _job(jobs).state == JobState.RUNNING


def test_fail_job_does_not_fail_a_job_whose_stage_already_succeeded() -> None:
    runner, jobs = _runner_with(_FakeMediaProcessor(_valid_probe()))
    job = _job(jobs)
    job.state = JobState.RUNNING
    job.stages.append(StageRun(stage=TERMINAL_STAGE, status=JobState.SUCCEEDED))
    jobs.save(job)
    runner.fail_job(_make_message(TERMINAL_STAGE), error_code="MaxDequeueExceeded")
    assert _job(jobs).state == JobState.SUCCEEDED


def test_message_kept_when_failure_cannot_be_persisted() -> None:
    runner, jobs = _runner_with(_RaisingMedia(PermanentStageError("bad")))
    original_save = jobs.save
    calls = {"n": 0}

    def flaky_save(job: Job) -> Job:
        calls["n"] += 1
        if calls["n"] >= 2:  # first save marks RUNNING; failure save raises
            raise RuntimeError("db down")
        return original_save(job)

    jobs.save = flaky_save  # type: ignore[method-assign]
    consumer = _OneShotConsumer(_make_message(StageName.VALIDATE), dequeue_count=1)
    drain_media_queues(runner=runner, consumer=consumer)
    assert consumer.deleted == []
    assert consumer.delayed == [60]
