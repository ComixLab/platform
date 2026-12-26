"""Unit tests for Stage 4 media analysis pipeline and OpenCV face detector strategies."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from apps.worker.config import WorkerSettings
from apps.worker.main import _stages_for_pool
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.opencv_analysis.adapter import (
    HaarFaceDetector,
    NoOpFaceDetector,
    OpenCVMediaAnalyzer,
    StubMediaAnalyzer,
    YuNetFaceDetector,
    _SampledFrame,
    _select_best_samples,
    build_face_detector,
)
from packages.core.domain import (
    Job,
    JobState,
    MediaAnalysisResult,
    MediaNormalizeOutput,
    MediaProbe,
    StageMessage,
    StageName,
    StageRun,
)
from packages.core.errors import MediaAnalysisError, PermanentStageError
from packages.core.ports import MediaAnalysisPort

WORKING_BUCKET = "cxl-working-media-dev"
STORY_BUCKET = "cxl-story-documents-dev"
WORKSPACE_ID = "ws_1"
PROJECT_ID = "prj_1"
JOB_ID = "job_1"
WORKING_COPY_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/video_normalized.mp4"
ANALYSIS_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/analysis/{JOB_ID}/analysis.v1.json"
FRAME_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/frames/frame_0001.jpg"
SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "packages" / "schemas" / "media_analysis.v1.json"
)


class _UnusedMediaProcessor:
    """MediaProcessorPort double for Stage 4 tests that never invoke FFmpeg."""

    def probe(self, src_path: Path) -> MediaProbe:
        del src_path
        raise AssertionError("probe should not be called in Stage 4 tests")

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        del src_path, video_out, audio_out, target_fps
        raise AssertionError("normalize should not be called in Stage 4 tests")


class _EmptyMediaAnalyzer(MediaAnalysisPort):
    """MediaAnalysisPort double returning zero shots and zero frames."""

    def analyze(
        self,
        video_path: Path,
        frames_dir: Path,
        *,
        max_frames: int = 120,
    ) -> MediaAnalysisResult:
        del video_path, frames_dir, max_frames
        return MediaAnalysisResult(
            duration_ms=2500,
            analyzer_id="empty",
            shots=(),
            frames=(),
        )


def _load_schema() -> dict[str, object]:
    raw = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _assert_json_type(value: object, expected: str) -> None:
    if expected == "string":
        assert isinstance(value, str)
    elif expected == "integer":
        assert isinstance(value, int) and not isinstance(value, bool)
    elif expected == "number":
        assert isinstance(value, int | float) and not isinstance(value, bool)
    elif expected == "boolean":
        assert isinstance(value, bool)
    elif expected == "array":
        assert isinstance(value, list)


def _validate_object(obj: dict[str, object], schema: dict[str, object]) -> None:
    required = schema["required"]
    properties = schema["properties"]
    assert isinstance(required, list)
    assert isinstance(properties, dict)
    for key in required:
        assert key in obj, f"missing required key: {key}"
    for key, value in obj.items():
        prop = properties.get(key)
        if not isinstance(prop, dict):
            continue
        prop_type = prop.get("type")
        if isinstance(prop_type, str):
            _assert_json_type(value, prop_type)
        elif isinstance(prop_type, list) and value is not None:
            _assert_json_type(value, str(prop_type[0]))


def _validate_against_schema(document: dict[str, object]) -> None:
    schema = _load_schema()
    _validate_object(document, schema)
    assert document["schema_version"] == "1.0"
    defs = schema["$defs"]
    assert isinstance(defs, dict)
    shot_schema = defs["ShotBoundary"]
    frame_schema = defs["CandidateFrame"]
    face_schema = defs["FaceBox"]
    assert isinstance(shot_schema, dict)
    assert isinstance(frame_schema, dict)
    assert isinstance(face_schema, dict)

    shots = document["shots"]
    assert isinstance(shots, list)
    for shot in shots:
        assert isinstance(shot, dict)
        _validate_object(shot, shot_schema)

    frames = document["frames"]
    assert isinstance(frames, list)
    for frame in frames:
        assert isinstance(frame, dict)
        _validate_object(frame, frame_schema)
        faces = frame["faces"]
        assert isinstance(faces, list)
        for face in faces:
            assert isinstance(face, dict)
            _validate_object(face, face_schema)


def _seed_job(
    jobs: InMemoryJobRepository,
    *,
    state: JobState = JobState.RUNNING,
    stages: list[StageRun] | None = None,
) -> Job:
    job = Job(
        id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        idempotency_key=f"{JOB_ID}:init",
        state=state,
        stages=list(stages) if stages is not None else [],
    )
    jobs.create(job)
    return job


def _make_message(working_copy_key: str = WORKING_COPY_KEY) -> StageMessage:
    return StageMessage(
        job_id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        stage=StageName.ANALYZE,
        idempotency_key=f"{JOB_ID}:analyze",
        payload={
            "working_copy_key": working_copy_key,
            "transcript_key": "ws_1/prj_1/transcripts/job_1/transcript.v1.json",
        },
    )


def _make_runner(
    jobs: InMemoryJobRepository,
    workflow: InMemoryWorkflowAdapter,
    storage: InMemoryStorageAdapter,
    analyzer: MediaAnalysisPort,
) -> StageRunner:
    return StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_UnusedMediaProcessor(),
        analyzer=analyzer,
        working_bucket=WORKING_BUCKET,
        story_bucket=STORY_BUCKET,
    )


def test_analyze_stage_happy_path_writes_valid_schema(tmp_path: Path) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    storage.put_bytes(bucket=WORKING_BUCKET, object_key=WORKING_COPY_KEY, data=b"fakemp4")
    _seed_job(jobs)

    runner = _make_runner(jobs, workflow, storage, StubMediaAnalyzer())
    runner.handle(_make_message())

    frame_out = tmp_path / "frame_0001.jpg"
    storage.download_file(bucket=WORKING_BUCKET, object_key=FRAME_KEY, dest_path=frame_out)
    assert frame_out.read_bytes().startswith(b"\xff\xd8")

    analysis_out = tmp_path / "analysis.v1.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=ANALYSIS_KEY, dest_path=analysis_out)
    document = json.loads(analysis_out.read_text(encoding="utf-8"))
    _validate_against_schema(document)
    assert document["job_id"] == JOB_ID
    assert document["workspace_id"] == WORKSPACE_ID
    assert document["project_id"] == PROJECT_ID
    assert document["working_copy_key"] == WORKING_COPY_KEY
    assert document["analyzer_id"] == "stub"
    assert len(document["shots"]) == 1
    assert len(document["frames"]) == 1
    assert document["frames"][0]["object_key"] == FRAME_KEY

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING
    stage = next(s for s in updated.stages if s.stage == StageName.ANALYZE)
    assert stage.status == JobState.SUCCEEDED
    assert stage.output_key == ANALYSIS_KEY
    assert stage.cache_key is not None


@pytest.mark.parametrize(
    "bad_key",
    [
        f"other_ws/{PROJECT_ID}/working/{JOB_ID}/video_normalized.mp4",
        f"{WORKSPACE_ID}/other_prj/working/{JOB_ID}/video_normalized.mp4",
        f"{WORKSPACE_ID}/{PROJECT_ID}/working/other_job/video_normalized.mp4",
    ],
)
def test_analyze_stage_rejects_cross_tenant_or_cross_job_key(bad_key: str) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    _seed_job(jobs)

    runner = _make_runner(jobs, workflow, storage, StubMediaAnalyzer())
    with pytest.raises(PermanentStageError, match="working_copy_key"):
        runner.handle(_make_message(working_copy_key=bad_key))

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.FAILED


def test_analyze_stage_handles_zero_shots_with_valid_schema(tmp_path: Path) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    storage.put_bytes(bucket=WORKING_BUCKET, object_key=WORKING_COPY_KEY, data=b"emptyvid")
    _seed_job(jobs)

    runner = _make_runner(jobs, workflow, storage, _EmptyMediaAnalyzer())
    runner.handle(_make_message())

    analysis_out = tmp_path / "analysis.v1.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=ANALYSIS_KEY, dest_path=analysis_out)
    document = json.loads(analysis_out.read_text(encoding="utf-8"))
    _validate_against_schema(document)
    assert document["shots"] == []
    assert document["frames"] == []

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING


def test_analyze_stage_skips_idempotently_and_heals_job_state() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    completed = StageRun(
        stage=StageName.ANALYZE,
        status=JobState.SUCCEEDED,
        output_key=ANALYSIS_KEY,
    )
    _seed_job(jobs, state=JobState.RUNNING, stages=[completed])

    runner = _make_runner(jobs, workflow, storage, StubMediaAnalyzer())
    runner.handle(_make_message())

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING


@pytest.mark.parametrize(
    ("pool", "expected"),
    [
        ("media", (StageName.VALIDATE, StageName.NORMALIZE, StageName.ANALYZE)),
        ("ai", (StageName.TRANSCRIBE, StageName.IDENTIFY_SPEAKERS)),
        (
            "all",
            (
                StageName.VALIDATE,
                StageName.NORMALIZE,
                StageName.TRANSCRIBE,
                StageName.ANALYZE,
                StageName.IDENTIFY_SPEAKERS,
            ),
        ),
    ],
)
def test_stages_for_pool_routing(
    pool: Literal["media", "ai", "all"],
    expected: tuple[StageName, ...],
) -> None:
    assert _stages_for_pool(pool) == expected


def test_worker_settings_rejects_too_small_visibility_timeout_for_analyze() -> None:
    with pytest.raises(ValidationError, match="worker_visibility_timeout_seconds"):
        WorkerSettings(
            media_probe_timeout_s=10,
            media_normalize_timeout_s=10,
            asr_timeout_s=10,
            media_analyze_timeout_s=300,
            worker_visibility_timeout_seconds=359,
        )


def test_select_best_samples_splits_shots_and_caps_max_frames() -> None:
    samples = [
        _SampledFrame(0, 640, 480, 10.0, 0.0, None),
        _SampledFrame(500, 640, 480, 50.0, 0.1, None),
        _SampledFrame(1200, 640, 480, 20.0, 0.8, None),
        _SampledFrame(1700, 640, 480, 80.0, 0.1, None),
        _SampledFrame(2500, 640, 480, 90.0, 0.9, None),
    ]

    grouped = _select_best_samples(
        samples,
        scene_threshold=0.5,
        min_shot_ms=1000,
        max_frames=3,
    )

    assert [shot_id for shot_id, _ in grouped] == ["shot_0001", "shot_0002", "shot_0003"]
    assert sum(len(items) for _, items in grouped) == 3
    assert grouped[0][1][0].sharpness_score == 50.0
    assert grouped[1][1][0].sharpness_score == 80.0
    assert grouped[2][1][0].sharpness_score == 90.0


def test_opencv_media_analyzer_enforces_monotonic_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeCapture:
        def isOpened(self) -> bool:  # noqa: N802
            return True

        def get(self, prop: int) -> float:
            del prop
            return 30.0

        def read(self) -> tuple[bool, Any]:
            return False, None

        def release(self) -> None:
            return None

    fake_cv2 = SimpleNamespace(
        CAP_PROP_FPS=5,
        CAP_PROP_FRAME_COUNT=7,
        VideoCapture=lambda _path: _FakeCapture(),
    )
    ticks = iter([100.0, 105.0])
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr(
        "packages.adapters.opencv_analysis.adapter.time.monotonic",
        lambda: next(ticks),
    )

    analyzer = OpenCVMediaAnalyzer(timeout_seconds=1.0)
    with pytest.raises(MediaAnalysisError, match="time budget"):
        analyzer.analyze(tmp_path / "video.mp4", tmp_path / "frames")


def test_build_face_detector_strategies(tmp_path: Path) -> None:
    assert isinstance(build_face_detector("none"), NoOpFaceDetector)
    assert isinstance(build_face_detector("haar"), HaarFaceDetector)

    with pytest.raises(MediaAnalysisError, match="model_path"):
        build_face_detector("yunet")

    model_file = tmp_path / "face_detection_yunet.onnx"
    model_file.write_bytes(b"fake-onnx")
    detector = build_face_detector("yunet", model_path=model_file, model_id="yunet-2023mar")
    assert isinstance(detector, YuNetFaceDetector)
    assert detector.strategy_id == "yunet:yunet-2023mar"
