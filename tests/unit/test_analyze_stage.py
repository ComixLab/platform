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
from apps.worker.handlers import StageSettings
from apps.worker.runner import StageRunner
from apps.worker.wiring import stages_for_pool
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
    build_face_detector,
)
from packages.adapters.opencv_analysis.sampling import (
    SampledFrame,
    prune_spool_files,
    select_best_samples,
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
_HEX_CHARS = set("0123456789abcdef")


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
    duration_ms = document["duration_ms"]
    assert isinstance(duration_ms, int) and duration_ms >= 0
    cache_key = document["cache_key"]
    assert isinstance(cache_key, str) and len(cache_key) == 64
    assert all(ch in _HEX_CHARS for ch in cache_key)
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
        start_ms = shot["start_ms"]
        end_ms = shot["end_ms"]
        assert isinstance(start_ms, int) and start_ms >= 0
        assert isinstance(end_ms, int) and end_ms >= start_ms

    frames = document["frames"]
    assert isinstance(frames, list)
    for frame in frames:
        assert isinstance(frame, dict)
        _validate_object(frame, frame_schema)
        ts_ms = frame["timestamp_ms"]
        sharpness = frame["sharpness_score"]
        width = frame["width"]
        height = frame["height"]
        assert isinstance(ts_ms, int) and ts_ms >= 0
        assert isinstance(sharpness, int | float) and sharpness >= 0
        assert isinstance(width, int) and width >= 1
        assert isinstance(height, int) and height >= 1
        faces = frame["faces"]
        assert isinstance(faces, list)
        for face in faces:
            assert isinstance(face, dict)
            _validate_object(face, face_schema)
            for field in ("x", "y", "w", "h", "confidence"):
                val = face[field]
                assert isinstance(val, int | float) and 0.0 <= float(val) <= 1.0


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
        settings=StageSettings(working_bucket=WORKING_BUCKET, story_bucket=STORY_BUCKET),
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
        ("media", (StageName.VALIDATE, StageName.NORMALIZE, StageName.ANALYZE, StageName.STYLIZE)),
        (
            "ai",
            (
                StageName.TRANSCRIBE,
                StageName.IDENTIFY_SPEAKERS,
                StageName.BUILD_STORY,
                StageName.PLAN_PAGES,
            ),
        ),
        (
            "all",
            (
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
            ),
        ),
    ],
)
def test_stages_for_pool_routing(
    pool: Literal["media", "ai", "all"],
    expected: tuple[StageName, ...],
) -> None:
    assert stages_for_pool(pool) == expected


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
        SampledFrame(0, 640, 480, 10.0, 0.0, spool_path=Path("s_0.jpg")),
        SampledFrame(500, 640, 480, 50.0, 0.1, spool_path=Path("s_1.jpg")),
        SampledFrame(1200, 640, 480, 20.0, 0.8, spool_path=Path("s_2.jpg")),
        SampledFrame(1700, 640, 480, 80.0, 0.1, spool_path=Path("s_3.jpg")),
        SampledFrame(2500, 640, 480, 90.0, 0.9, spool_path=Path("s_4.jpg")),
    ]

    grouped = select_best_samples(
        samples,
        scene_threshold=0.5,
        min_shot_ms=1000,
        max_frames=3,
    )

    assert [shot_id for shot_id, _, _, _ in grouped] == ["shot_0001", "shot_0002", "shot_0003"]
    assert [(start, end) for _, start, end, _ in grouped] == [
        (0, 500),
        (1200, 1700),
        (2500, 2500),
    ]
    assert sum(len(items) for _, _, _, items in grouped) == 3
    assert grouped[0][3][0].sharpness_score == 50.0
    assert grouped[1][3][0].sharpness_score == 80.0
    assert grouped[2][3][0].sharpness_score == 90.0


def test_stub_media_analyzer_max_frames_zero(tmp_path: Path) -> None:
    frames_dir = tmp_path / "frames"
    result = StubMediaAnalyzer().analyze(tmp_path / "video.mp4", frames_dir, max_frames=0)
    assert result.shots == ()
    assert result.frames == ()
    assert result.duration_ms == 10_000
    assert not frames_dir.exists()


class _FakeFrame:
    def __init__(self, sharpness: float) -> None:
        self.shape = (480, 640, 3)
        self.sharpness = sharpness


class _FakeCapture:
    def __init__(self, frames: list[_FakeFrame]) -> None:
        self._frames = frames
        self._index = 0

    def isOpened(self) -> bool:  # noqa: N802
        return True

    def get(self, prop: int) -> float:
        if prop == 5:
            return 2.0
        return float(len(self._frames))

    def read(self) -> tuple[bool, Any]:
        if self._index >= len(self._frames):
            return False, None
        frame = self._frames[self._index]
        self._index += 1
        return True, frame

    def grab(self) -> bool:
        if self._index >= len(self._frames):
            return False
        self._index += 1
        return True

    def retrieve(self) -> tuple[bool, Any]:
        return True, self._frames[self._index - 1]

    def release(self) -> None:
        return None


class _FakeCV2:
    CAP_PROP_FPS = 5
    CAP_PROP_FRAME_COUNT = 7
    COLOR_BGR2GRAY = 6
    CV_64F = 6
    HISTCMP_BHATTACHARYYA = 3
    IMWRITE_JPEG_QUALITY = 1

    def __init__(self, frames: list[_FakeFrame]) -> None:
        self._frames = frames
        self._saved: dict[str, Any] = {}

    def VideoCapture(self, _path: str) -> _FakeCapture:  # noqa: N802
        return _FakeCapture(self._frames)

    def cvtColor(self, frame: _FakeFrame, _code: int) -> _FakeFrame:  # noqa: N802
        return frame

    def Laplacian(self, frame: _FakeFrame, _depth: int) -> SimpleNamespace:  # noqa: N802
        return SimpleNamespace(var=lambda: frame.sharpness)

    def calcHist(self, *_args: Any) -> list[float]:  # noqa: N802
        return [1.0]

    def normalize(self, hist: list[float], _out: list[float]) -> list[float]:
        return hist

    def compareHist(self, _a: Any, _b: Any, _method: int) -> float:  # noqa: N802
        return 0.0

    def imwrite(self, path: str, image: Any, _params: Any = None) -> bool:
        self._saved[path] = image
        Path(path).write_bytes(b"\xff\xd8\xff\xd9")
        return True

    def imread(self, path: str) -> Any:
        return self._saved.get(path)


def test_opencv_media_analyzer_preserves_full_shot_interval_with_max_frames_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_frames = [_FakeFrame(10.0), _FakeFrame(80.0), _FakeFrame(20.0)]
    monkeypatch.setitem(sys.modules, "cv2", _FakeCV2(fake_frames))

    analyzer = OpenCVMediaAnalyzer(sample_interval_ms=500, min_shot_ms=1000)
    result = analyzer.analyze(tmp_path / "video.mp4", tmp_path / "frames", max_frames=1)

    assert len(result.shots) == 1
    assert result.shots[0].start_ms == 0
    assert result.shots[0].end_ms == 1000
    assert len(result.frames) == 1
    assert result.frames[0].sharpness_score == 80.0
    assert (tmp_path / "frames" / result.frames[0].local_filename).is_file()


def test_opencv_media_analyzer_enforces_monotonic_deadline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_cv2 = SimpleNamespace(
        CAP_PROP_FPS=5,
        CAP_PROP_FRAME_COUNT=7,
        VideoCapture=lambda _path: _FakeCapture([]),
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


def test_prune_spool_files_preserves_each_shot_before_evicting_last_frame(tmp_path: Path) -> None:
    shot_a_sharp = tmp_path / "a1.jpg"
    shot_a_soft = tmp_path / "a2.jpg"
    shot_b_only = tmp_path / "b1.jpg"
    for path in (shot_a_sharp, shot_a_soft, shot_b_only):
        path.write_bytes(b"jpg")

    samples = [
        SampledFrame(0, 16, 16, 100.0, 0.0, shot_a_sharp),
        SampledFrame(500, 16, 16, 90.0, 0.0, shot_a_soft),
        SampledFrame(1500, 16, 16, 10.0, 0.9, shot_b_only),
    ]
    prune_spool_files(samples, max_frames=2, scene_threshold=0.35, min_shot_ms=1000)

    assert samples[0].spool_path == shot_a_sharp
    assert samples[1].spool_path is None
    assert samples[2].spool_path == shot_b_only
    assert shot_a_sharp.exists()
    assert not shot_a_soft.exists()
    assert shot_b_only.exists()
