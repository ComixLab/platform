"""Unit tests for Stage 3 transcription pipeline and faster-whisper adapter."""

from __future__ import annotations

import json
import time
import types
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

import pytest
from pydantic import ValidationError

from apps.worker.config import WorkerSettings
from apps.worker.handlers import StageSettings
from apps.worker.runner import StageRunner
from apps.worker.wiring import stages_for_pool
from packages.adapters.faster_whisper.adapter import map_whisper_segments
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.core.domain import (
    Job,
    JobState,
    MediaNormalizeOutput,
    MediaProbe,
    StageMessage,
    StageName,
    StageRun,
    TranscriptResult,
    TranscriptSegment,
    TranscriptWord,
)
from packages.core.errors import PermanentStageError, TranscriptionError

WORKING_BUCKET = "cxl-working-media-dev"
STORY_BUCKET = "cxl-story-documents-dev"
WORKSPACE_ID = "ws_1"
PROJECT_ID = "prj_1"
JOB_ID = "job_1"
AUDIO_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/audio_16k.wav"
WORKING_COPY_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/working/{JOB_ID}/video_normalized.mp4"
TRANSCRIPT_KEY = f"{WORKSPACE_ID}/{PROJECT_ID}/transcripts/{JOB_ID}/transcript.v1.json"
SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "packages" / "schemas" / "transcript_document.v1.json"
)


class _UnusedMediaProcessor:
    """MediaProcessorPort double for Stage 3 tests that never invoke FFmpeg."""

    def probe(self, src_path: Path) -> MediaProbe:
        del src_path
        raise AssertionError("probe should not be called in Stage 3 tests")

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        del src_path, video_out, audio_out, target_fps
        raise AssertionError("normalize should not be called in Stage 3 tests")


class _FakeTranscriber:
    """TranscriptionPort test double returning a configured TranscriptResult."""

    def __init__(self, result: TranscriptResult) -> None:
        self._result = result
        self.calls: list[tuple[Path, str | None]] = []

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
    ) -> TranscriptResult:
        self.calls.append((audio_path, language))
        return self._result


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
    seg_schema = defs["TranscriptSegment"]
    word_schema = defs["TranscriptWord"]
    assert isinstance(seg_schema, dict) and isinstance(word_schema, dict)
    segments = document["segments"]
    assert isinstance(segments, list)
    for seg in segments:
        assert isinstance(seg, dict)
        _validate_object(seg, seg_schema)
        words = seg["words"]
        assert isinstance(words, list)
        for word in words:
            assert isinstance(word, dict)
            _validate_object(word, word_schema)


def _seed_job(jobs: InMemoryJobRepository, stages: list[StageRun] | None = None) -> Job:
    job = Job(
        id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        idempotency_key=f"{JOB_ID}:init",
        state=JobState.RUNNING,
        stages=list(stages) if stages is not None else [],
    )
    jobs.create(job)
    return job


def _make_message(
    audio_track_key: str = AUDIO_KEY,
    working_copy_key: str = WORKING_COPY_KEY,
) -> StageMessage:
    return StageMessage(
        job_id=JOB_ID,
        workspace_id=WORKSPACE_ID,
        project_id=PROJECT_ID,
        stage=StageName.TRANSCRIBE,
        idempotency_key=f"{JOB_ID}:transcribe",
        payload={
            "audio_track_key": audio_track_key,
            "working_copy_key": working_copy_key,
        },
    )


def _sample_result() -> TranscriptResult:
    word_one = TranscriptWord(word="Hello", start_ms=100, end_ms=450, probability=0.98)
    word_two = TranscriptWord(word="world", start_ms=500, end_ms=920, probability=0.95)
    segment = TranscriptSegment(
        id=0,
        start_ms=100,
        end_ms=920,
        text="Hello world",
        words=(word_one, word_two),
        avg_logprob=-0.12,
        no_speech_prob=0.01,
    )
    return TranscriptResult(
        language="en",
        language_probability=0.99,
        duration_ms=1000,
        model_name="small",
        segments=(segment,),
    )


def test_transcribe_stage_happy_path_writes_valid_schema(tmp_path: Path) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    transcriber = _FakeTranscriber(_sample_result())

    storage.put_bytes(bucket=WORKING_BUCKET, object_key=AUDIO_KEY, data=b"RIFFfakewav")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_UnusedMediaProcessor(),
        transcriber=transcriber,
        settings=StageSettings(working_bucket=WORKING_BUCKET, story_bucket=STORY_BUCKET),
    )
    runner.handle(_make_message())

    assert len(transcriber.calls) == 1
    assert transcriber.calls[0][0].name == "audio_16k.wav"

    out_path = tmp_path / "transcript.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=TRANSCRIPT_KEY, dest_path=out_path)
    document = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_against_schema(document)
    assert document["schema_version"] == "1.0"
    assert document["job_id"] == JOB_ID
    assert document["workspace_id"] == WORKSPACE_ID
    assert document["project_id"] == PROJECT_ID
    assert document["audio_key"] == AUDIO_KEY
    assert len(document["segments"]) == 1

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING
    stage = next(s for s in updated.stages if s.stage == StageName.TRANSCRIBE)
    assert stage.status == JobState.SUCCEEDED
    assert stage.output_key == TRANSCRIPT_KEY
    assert stage.cache_key is not None

    enqueued = [msg for msg in workflow.enqueued if msg.stage == StageName.ANALYZE]
    assert len(enqueued) == 1
    assert enqueued[0].payload["working_copy_key"] == WORKING_COPY_KEY
    assert enqueued[0].payload["transcript_key"] == TRANSCRIPT_KEY


@pytest.mark.parametrize(
    "bad_key",
    [
        f"other_ws/{PROJECT_ID}/working/{JOB_ID}/audio_16k.wav",
        f"{WORKSPACE_ID}/other_prj/working/{JOB_ID}/audio_16k.wav",
        f"{WORKSPACE_ID}/{PROJECT_ID}/working/other_job/audio_16k.wav",
    ],
)
def test_transcribe_stage_rejects_cross_tenant_or_cross_job_key(bad_key: str) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    transcriber = _FakeTranscriber(_sample_result())
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_UnusedMediaProcessor(),
        transcriber=transcriber,
        settings=StageSettings(working_bucket=WORKING_BUCKET, story_bucket=STORY_BUCKET),
    )
    with pytest.raises(PermanentStageError, match="audio_track_key"):
        runner.handle(_make_message(audio_track_key=bad_key))

    assert transcriber.calls == []
    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.FAILED


def test_transcribe_stage_handles_silent_audio_with_valid_schema(tmp_path: Path) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    silent_result = TranscriptResult(
        language="en",
        language_probability=0.95,
        duration_ms=2500,
        model_name="small",
        segments=(),
    )
    transcriber = _FakeTranscriber(silent_result)

    storage.put_bytes(bucket=WORKING_BUCKET, object_key=AUDIO_KEY, data=b"RIFFsilent")
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_UnusedMediaProcessor(),
        transcriber=transcriber,
        settings=StageSettings(working_bucket=WORKING_BUCKET, story_bucket=STORY_BUCKET),
    )
    runner.handle(_make_message())

    out_path = tmp_path / "transcript.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=TRANSCRIPT_KEY, dest_path=out_path)
    document = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_against_schema(document)
    assert document["segments"] == []

    updated = jobs.get(workspace_id=WORKSPACE_ID, job_id=JOB_ID)
    assert updated is not None
    assert updated.state == JobState.RUNNING


def test_transcribe_stage_skips_idempotently_when_already_succeeded() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    transcriber = _FakeTranscriber(_sample_result())
    completed = StageRun(
        stage=StageName.TRANSCRIBE,
        status=JobState.SUCCEEDED,
        output_key=TRANSCRIPT_KEY,
    )
    _seed_job(jobs, stages=[completed])

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_UnusedMediaProcessor(),
        transcriber=transcriber,
        settings=StageSettings(working_bucket=WORKING_BUCKET, story_bucket=STORY_BUCKET),
    )
    runner.handle(_make_message())

    assert transcriber.calls == []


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


def test_worker_settings_rejects_too_small_visibility_timeout_for_asr() -> None:
    with pytest.raises(ValidationError, match="worker_visibility_timeout_seconds"):
        WorkerSettings(
            media_probe_timeout_s=10,
            media_normalize_timeout_s=10,
            asr_timeout_s=1000,
            worker_visibility_timeout_seconds=1059,
        )


def test_map_whisper_segments_converts_seconds_to_ms_and_words() -> None:
    raw_word = SimpleNamespace(word="hello", start=0.1234, end=0.4567, probability=0.91)
    raw_segment = SimpleNamespace(
        id=3,
        start=0.1,
        end=1.255,
        text="hello",
        words=[raw_word],
        avg_logprob=-0.25,
        no_speech_prob=0.05,
    )

    mapped = map_whisper_segments([raw_segment])

    assert len(mapped) == 1
    seg = mapped[0]
    assert seg.id == 3
    assert seg.start_ms == 100
    assert seg.end_ms == 1255
    assert seg.text == "hello"
    assert seg.avg_logprob == pytest.approx(-0.25)
    assert seg.no_speech_prob == pytest.approx(0.05)
    assert len(seg.words) == 1
    word = seg.words[0]
    assert word.word == "hello"
    assert word.start_ms == 123
    assert word.end_ms == 457
    assert word.probability == pytest.approx(0.91)


def test_map_whisper_segments_raises_when_deadline_exceeded() -> None:
    raw_segment = types.SimpleNamespace(id=0, start=0.0, end=1.0, text="hi", words=[])

    with pytest.raises(TranscriptionError, match="time budget"):
        map_whisper_segments([raw_segment], deadline=time.monotonic() - 1)


def test_adapter_records_model_id_not_model_path() -> None:
    from packages.adapters.faster_whisper.adapter import FasterWhisperAdapter

    class _FakeModel:
        def transcribe(self, *_args: object, **_kwargs: object) -> tuple[list[object], object]:
            info = types.SimpleNamespace(language="en", language_probability=0.9, duration=1.0)
            return [], info

    adapter = FasterWhisperAdapter(
        model_name="/opt/models/asr",
        model_id="Systran/faster-whisper-small@abc",
        model=_FakeModel(),
    )

    result = adapter.transcribe(Path("unused.wav"))

    assert result.model_name == "Systran/faster-whisper-small@abc"
