"""Unit tests for Stage 6 (`comixlab.ai.build-story`), strategies, and GET /v1/jobs/{id}/story."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.worker.runner import StageRunner
from apps.worker.stages.build_story import run_build_story_stage
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.story_builder import (
    HeuristicStoryBuilder,
    SingleSceneStoryBuilder,
    StubStoryBuilder,
    build_story_builder,
)
from packages.core.domain import (
    CandidateFrame,
    ConfirmedCharacter,
    FaceBox,
    Job,
    JobState,
    MediaAnalysisDocument,
    ShotBoundary,
    SpeakerCluster,
    SpeakerDocument,
    SpeakerMapping,
    SpeakerTurn,
    StageMessage,
    StageName,
    StageRun,
    StorySignals,
    StoryTimeRange,
    TranscriptDocument,
    TranscriptSegment,
    TranscriptWord,
)
from packages.core.errors import PermanentStageError

STORY_BUCKET = "cxl-story-documents-dev"
WS_ID = "ws_story"
PRJ_ID = "prj_story"
JOB_ID = "job_story_01"


def _assert_matches_story_schema(doc: dict[str, Any]) -> None:
    """Strict structural check matching packages/schemas/story_document.v1.schema.json."""
    assert set(doc.keys()) == {"schema_version", "source", "characters", "signals", "scenes"}
    assert doc["schema_version"] == "1.0"
    src = doc["source"]
    assert set(src.keys()) == {"type", "id", "duration_ms"}
    assert src["type"] == "video" and isinstance(src["id"], str) and len(src["id"]) >= 1
    assert isinstance(src["duration_ms"], int) and src["duration_ms"] >= 0
    for char in doc["characters"]:
        assert set(char.keys()) <= {"id", "name", "aliases"}
        assert isinstance(char["id"], str) and char["id"]
        assert isinstance(char["name"], str) and char["name"]
    sig = doc["signals"]
    assert set(sig.keys()) == {"must_include", "must_exclude"}
    for key in ("must_include", "must_exclude"):
        for rng in sig[key]:
            assert set(rng.keys()) <= {"start_ms", "end_ms", "note"}
            assert rng["start_ms"] >= 0 and rng["end_ms"] >= rng["start_ms"]
            if "note" in rng:
                assert isinstance(rng["note"], str)
    for scene in doc["scenes"]:
        assert set(scene.keys()) == {"id", "summary", "importance", "reason", "beats"}
        assert scene["id"] and 0.0 <= scene["importance"] <= 1.0
        for beat in scene["beats"]:
            assert set(beat.keys()) == {
                "id",
                "start_ms",
                "end_ms",
                "speaker",
                "original_text",
                "language",
                "confidence",
                "candidate_frames",
            }
            assert beat["id"] and beat["start_ms"] >= 0 and beat["end_ms"] >= beat["start_ms"]
            assert beat["speaker"] is None or isinstance(beat["speaker"], str)
            assert 0.0 <= beat["confidence"] <= 1.0
            assert all(isinstance(fid, str) for fid in beat["candidate_frames"])


def _sample_artifacts() -> tuple[TranscriptDocument, MediaAnalysisDocument, SpeakerDocument]:
    t_key = f"{WS_ID}/{PRJ_ID}/transcripts/{JOB_ID}/transcript.v1.json"
    a_key = f"{WS_ID}/{PRJ_ID}/analysis/{JOB_ID}/analysis.v1.json"
    transcript = TranscriptDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        audio_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/audio_16k_mono.wav",
        language="hi-Latn",
        language_probability=0.94,
        duration_ms=9000,
        model_name="small",
        segments=(
            TranscriptSegment(
                id=0,
                start_ms=0,
                end_ms=2000,
                text="Chalo chai peete hain, aaj मौसम mast hai!",
                words=(TranscriptWord("Chalo", 0, 500, 0.92),),
            ),
            TranscriptSegment(
                id=1,
                start_ms=2200,
                end_ms=4000,
                text="Haan bilkul, let's go!",
                words=(TranscriptWord("Haan", 2200, 2600, 0.88),),
            ),
            TranscriptSegment(
                id=2,
                start_ms=7000,
                end_ms=8800,
                text="Wait, did we forget the camera?",
                words=(TranscriptWord("Wait", 7000, 7400, 0.95),),
            ),
        ),
    )
    analysis = MediaAnalysisDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        working_copy_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/video_normalized.mp4",
        cache_key="a_cache",
        analyzer_id="opencv+yunet",
        duration_ms=9000,
        shots=(
            ShotBoundary("shot_001", 0, 5000, ("frame_001", "frame_002")),
            ShotBoundary("shot_002", 5000, 9000, ("frame_003",)),
        ),
        frames=(
            CandidateFrame("frame_001", 500, "shot_001", "k1", 50.0, 1280, 720, ()),
            CandidateFrame(
                "frame_002",
                1200,
                "shot_001",
                "k2",
                30.0,
                1280,
                720,
                (FaceBox(0.1, 0.1, 0.2, 0.2, 0.95),),
            ),
            CandidateFrame("frame_003", 7500, "shot_002", "k3", 80.0, 1280, 720, ()),
        ),
    )
    speakers = SpeakerDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        transcript_key=t_key,
        analysis_key=a_key,
        cache_key="s_cache",
        diarizer_id="pause_heuristic",
        status="confirmed",
        speakers=(
            SpeakerCluster("spk_1", "Speaker 1", 2, 3800, "Chalo chai...", 0, 2000, "frame_002"),
            SpeakerCluster("spk_2", "Speaker 2", 1, 1800, "Haan bilkul", 2200, 4000, "frame_002"),
        ),
        turns=(
            SpeakerTurn(0, 0, 2000, "spk_1", "Chalo chai peete hain, aaj मौसम mast hai!", 0.92),
            SpeakerTurn(1, 2200, 4000, "spk_2", "Haan bilkul, let's go!", 0.88),
            SpeakerTurn(2, 7000, 8800, "spk_1", "Wait, did we forget the camera?", 0.95),
        ),
        characters=(
            ConfirmedCharacter("char_a", "Aarav", ("Aaru",)),
            ConfirmedCharacter("char_m", "Meera", ()),
        ),
        mappings=(
            SpeakerMapping("spk_1", "char_a"),
            SpeakerMapping("spk_2", "char_m"),
        ),
        confirmed_at="2026-12-27T00:00:00+00:00",
    )
    return transcript, analysis, speakers


def _seed_storage(
    storage: InMemoryStorageAdapter,
    *,
    speakers_status: str = "confirmed",
) -> tuple[str, str, str]:
    transcript, analysis, speakers = _sample_artifacts()
    t_key = speakers.transcript_key
    a_key = speakers.analysis_key
    s_key = f"{WS_ID}/{PRJ_ID}/speakers/{JOB_ID}/speakers.confirmed.abc123def456.v1.json"
    with tempfile.TemporaryDirectory() as tmp:
        import dataclasses

        for key, doc in (
            (t_key, dataclasses.asdict(transcript)),
            (a_key, dataclasses.asdict(analysis)),
            (s_key, {**dataclasses.asdict(speakers), "status": speakers_status}),
        ):
            p = Path(tmp) / Path(key).name
            p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            storage.upload_file(
                bucket=STORY_BUCKET, object_key=key, src_path=p, content_type="application/json"
            )
    return t_key, a_key, s_key


def test_heuristic_groups_scenes_preserves_hinglish_and_prioritizes_faces() -> None:
    transcript, analysis, speakers = _sample_artifacts()
    result = HeuristicStoryBuilder(scene_pause_ms=2500, max_frames_per_beat=1).build(
        source_id=JOB_ID, transcript=transcript, analysis=analysis, speakers=speakers
    )
    assert result.builder_id == "heuristic"
    assert len(result.document.scenes) == 2
    first_beat = result.document.scenes[0].beats[0]
    assert first_beat.original_text == "Chalo chai peete hain, aaj मौसम mast hai!"
    assert first_beat.language == "hi-Latn"
    assert first_beat.speaker == "char_a"
    # Face frame (frame_002) beats sharper faceless frame (frame_001) when max_frames_per_beat=1
    assert first_beat.candidate_frames == ("frame_002",)
    assert result.document.scenes[0].importance > result.document.scenes[1].importance


def test_signals_must_include_overrides_must_exclude_and_boosts_importance() -> None:
    transcript, analysis, speakers = _sample_artifacts()
    signals = StorySignals(
        must_include=(StoryTimeRange(start_ms=7000, end_ms=8800, note="climax"),),
        must_exclude=(
            StoryTimeRange(start_ms=2000, end_ms=4100),
            StoryTimeRange(start_ms=7000, end_ms=8800),
        ),
    )
    result = HeuristicStoryBuilder().build(
        source_id=JOB_ID,
        transcript=transcript,
        analysis=analysis,
        speakers=speakers,
        signals=signals,
    )
    texts = [b.original_text for s in result.document.scenes for b in s.beats]
    assert "Haan bilkul, let's go!" not in texts
    assert "Wait, did we forget the camera?" in texts
    assert result.document.scenes[-1].importance == 1.0
    assert result.document.scenes[-1].reason == "must_include signal"


def test_all_three_builder_strategies_work_via_factory() -> None:
    transcript, analysis, speakers = _sample_artifacts()
    for backend, expected_cls in (
        ("heuristic", HeuristicStoryBuilder),
        ("single_scene", SingleSceneStoryBuilder),
        ("stub", StubStoryBuilder),
    ):
        builder = build_story_builder(backend)  # type: ignore[arg-type]
        assert isinstance(builder, expected_cls)
        res = builder.build(
            source_id=JOB_ID, transcript=transcript, analysis=analysis, speakers=speakers
        )
        assert res.builder_id == backend
        assert len(res.document.scenes) >= 1


def test_stage_rejects_unconfirmed_speakers() -> None:
    storage = InMemoryStorageAdapter()
    t_key, a_key, s_key = _seed_storage(storage, speakers_status="awaiting_confirmation")
    msg = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.BUILD_STORY,
        idempotency_key=f"{JOB_ID}:build-story",
        payload={"transcript_key": t_key, "analysis_key": a_key, "speakers_key": s_key},
    )
    with pytest.raises(PermanentStageError, match="confirmed"):
        run_build_story_stage(
            msg, storage=storage, story_builder=StubStoryBuilder(), story_bucket=STORY_BUCKET
        )


def test_confirm_speakers_enqueues_stage6_and_get_story_returns_valid_schema() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)
    t_key, a_key, s_key = _seed_storage(container.storage, speakers_status="awaiting_confirmation")
    job = Job(
        id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        idempotency_key="idem-story",
        state=JobState.WAITING_FOR_USER,
        stages=[
            StageRun(
                stage=StageName.IDENTIFY_SPEAKERS,
                status=JobState.WAITING_FOR_USER,
                output_key=s_key,
            )
        ],
    )
    container.jobs.create(job)
    client = TestClient(create_app(container))
    headers = {"X-Workspace-Id": WS_ID}

    # Before Stage 6 runs, GET /story returns 409
    assert client.get(f"/v1/jobs/{JOB_ID}/story", headers=headers).status_code == 409

    # Confirm speakers with signals -> job moves to RUNNING and enqueues BUILD_STORY
    confirm_resp = client.post(
        f"/v1/jobs/{JOB_ID}/confirm-speakers",
        headers=headers,
        json={
            "characters": [
                {"id": "char_a", "name": "Aarav", "aliases": ["Aaru"]},
                {"id": "char_m", "name": "Meera", "aliases": []},
            ],
            "mappings": [
                {"speaker_id": "spk_1", "character_id": "char_a"},
                {"speaker_id": "spk_2", "character_id": "char_m"},
            ],
            "signals": {
                "must_include": [{"start_ms": 7000, "end_ms": 8800, "note": "key moment"}],
                "must_exclude": [],
            },
        },
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["state"] == "running"

    queued = container.workflow.receive_messages(StageName.BUILD_STORY, max_messages=1)
    assert len(queued) == 1
    assert queued[0].message.payload["transcript_key"] == t_key
    assert queued[0].message.payload["analysis_key"] == a_key

    # Execute Stage 6 via StageRunner
    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        story_builder=HeuristicStoryBuilder(),
    )
    runner.handle(queued[0].message)
    updated_job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert updated_job is not None
    assert updated_job.state == JobState.RUNNING
    plan_msgs = container.workflow.receive_messages(StageName.PLAN_PAGES, max_messages=1)
    assert len(plan_msgs) == 1
    story_stage = next(s for s in updated_job.stages if s.stage == StageName.BUILD_STORY)
    assert story_stage.output_key is not None
    assert "/stories/" in story_stage.output_key and story_stage.output_key.endswith(".v1.json")

    # Tenant isolation: another workspace gets 404
    other_resp = client.get(f"/v1/jobs/{JOB_ID}/story", headers={"X-Workspace-Id": "ws_other"})
    assert other_resp.status_code == 404

    # Same tenant gets valid StoryDocumentV1
    story_resp = client.get(f"/v1/jobs/{JOB_ID}/story", headers=headers)
    assert story_resp.status_code == 200
    _assert_matches_story_schema(story_resp.json())


def test_ai_and_all_pools_include_build_story() -> None:
    assert StageName.BUILD_STORY in stages_for_pool("ai")
    assert StageName.BUILD_STORY in stages_for_pool("all")
    assert StageName.BUILD_STORY not in stages_for_pool("media")
    # Sanity check helper rejects extra properties
    with pytest.raises(AssertionError):
        _assert_matches_story_schema({"schema_version": "1.0", "extra": True})
    assert isinstance(InMemoryJobRepository(), InMemoryJobRepository)


def test_confirm_speakers_reverts_to_waiting_on_enqueue_failure_and_allows_retry() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)
    _, _, s_key = _seed_storage(container.storage, speakers_status="awaiting_confirmation")
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-retry",
            state=JobState.WAITING_FOR_USER,
            stages=[
                StageRun(
                    stage=StageName.IDENTIFY_SPEAKERS,
                    status=JobState.WAITING_FOR_USER,
                    output_key=s_key,
                )
            ],
        )
    )
    orig_enqueue = container.workflow.enqueue_stage
    calls = {"n": 0}

    def _flaky_enqueue(msg: StageMessage) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("queue down")
        orig_enqueue(msg)

    container.workflow.enqueue_stage = _flaky_enqueue  # type: ignore[method-assign]
    client = TestClient(create_app(container))
    headers = {"X-Workspace-Id": WS_ID}
    body = {
        "characters": [
            {"id": "char_a", "name": "Aarav", "aliases": []},
            {"id": "char_m", "name": "Meera", "aliases": []},
        ],
        "mappings": [
            {"speaker_id": "spk_1", "character_id": "char_a"},
            {"speaker_id": "spk_2", "character_id": None},
        ],
        "signals": {"must_include": [{"start_ms": 0, "end_ms": 2000}], "must_exclude": []},
    }
    first = client.post(f"/v1/jobs/{JOB_ID}/confirm-speakers", headers=headers, json=body)
    assert first.status_code == 503
    reverted = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert reverted is not None and reverted.state == JobState.WAITING_FOR_USER
    assert reverted.stages[0].status == JobState.WAITING_FOR_USER
    assert reverted.stages[0].output_key == s_key

    second = client.post(f"/v1/jobs/{JOB_ID}/confirm-speakers", headers=headers, json=body)
    assert second.status_code == 200
    assert second.json()["state"] == "running"

    queued = container.workflow.receive_messages(StageName.BUILD_STORY, max_messages=1)
    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        story_builder=HeuristicStoryBuilder(),
    )
    # Simulate a transient error_code before a successful retry -> must be cleared.
    job_now = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job_now is not None
    job_now.stages.append(
        StageRun(stage=StageName.BUILD_STORY, status=JobState.FAILED, error_code="TransientError")
    )
    container.jobs.save(job_now)
    runner.handle(queued[0].message)
    done = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert done is not None
    story_run = next(s for s in done.stages if s.stage == StageName.BUILD_STORY)
    assert story_run.error_code is None

    # GET /story omits unset signal "note" while keeping narrator "speaker": null.
    story_json = client.get(f"/v1/jobs/{JOB_ID}/story", headers=headers).json()
    _assert_matches_story_schema(story_json)
    assert "note" not in story_json["signals"]["must_include"][0]
    beats = [b for s in story_json["scenes"] for b in s["beats"]]
    assert any(b["speaker"] is None for b in beats)


def test_get_story_returns_500_for_invalid_key_or_missing_blob() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    headers = {"X-Workspace-Id": WS_ID}
    container.jobs.create(
        Job(
            id="job_bad_key",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-bad-key",
            state=JobState.SUCCEEDED,
            stages=[
                StageRun(
                    stage=StageName.BUILD_STORY,
                    status=JobState.SUCCEEDED,
                    output_key="other_ws/prj/stories/job_bad_key/story.v1.json",
                )
            ],
        )
    )
    container.jobs.create(
        Job(
            id="job_missing_blob",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-missing",
            state=JobState.SUCCEEDED,
            stages=[
                StageRun(
                    stage=StageName.BUILD_STORY,
                    status=JobState.SUCCEEDED,
                    output_key=f"{WS_ID}/{PRJ_ID}/stories/job_missing_blob/story.123456789abc.v1.json",
                )
            ],
        )
    )
    client = TestClient(create_app(container))
    assert client.get("/v1/jobs/job_bad_key/story", headers=headers).status_code == 500
    assert client.get("/v1/jobs/job_missing_blob/story", headers=headers).status_code == 500


def test_parse_speakers_null_entries_raise_permanent_error() -> None:
    from apps.worker.stages.artifact_parsing import parse_speakers

    base = {
        "schema_version": "1.0",
        "job_id": JOB_ID,
        "workspace_id": WS_ID,
        "project_id": PRJ_ID,
        "transcript_key": "t",
        "analysis_key": "a",
        "cache_key": "c",
        "diarizer_id": "stub",
        "status": "confirmed",
        "speakers": [],
        "turns": [],
        "mappings": [],
    }
    with pytest.raises(PermanentStageError):
        parse_speakers({**base, "speakers": [None]})
    with pytest.raises(PermanentStageError):
        parse_speakers({**base, "mappings": [None]})


def test_shot_cut_at_adjacent_beat_boundary_splits_scene() -> None:
    from packages.adapters.story_builder.scoring import group_beats_into_scenes
    from packages.core.domain import StoryBeat

    beats = [
        StoryBeat("b1", 0, 2000, "c1", "hi", "en", 0.9, ()),
        StoryBeat("b2", 2000, 4000, "c1", "there", "en", 0.9, ()),
    ]
    with_cut = (ShotBoundary("s1", 0, 2000, ()), ShotBoundary("s2", 2000, 4000, ()))
    no_cut = (ShotBoundary("s1", 0, 4000, ()),)
    assert len(group_beats_into_scenes(beats, with_cut, pause_threshold_ms=2500)) == 2
    assert len(group_beats_into_scenes(beats, no_cut, pause_threshold_ms=2500)) == 1


def test_zero_length_beat_at_shot_start_splits_scene() -> None:
    from packages.adapters.story_builder.scoring import group_beats_into_scenes
    from packages.core.domain import StoryBeat

    beats = [
        StoryBeat("b1", 2000, 2000, "c1", "hi", "en", 0.9, ()),
        StoryBeat("b2", 3000, 4000, "c1", "there", "en", 0.9, ()),
    ]
    cut = (ShotBoundary("s1", 2000, 4000, ()),)
    assert len(group_beats_into_scenes(beats, cut, pause_threshold_ms=2500)) == 2


def test_failed_revert_after_failed_enqueue_still_returns_503_and_retries(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from apps.api import speaker_review as review

    calls = {"n": 0}

    class _Jobs:
        def revert_stage_to_waiting(self, **_: object) -> None:
            calls["n"] += 1
            raise RuntimeError("db down")

    class _Workflow:
        def enqueue_stage(self, _: object) -> None:
            raise RuntimeError("queue down")

    class _Container:
        jobs = _Jobs()
        workflow = _Workflow()

    job = Job(
        id=JOB_ID, workspace_id=WS_ID, project_id="prj_1", idempotency_key="k",
        state=JobState.RUNNING, stages=[],
    )
    with pytest.raises(HTTPException) as err:
        review.enqueue_build_story(
            _Container(), job, transcript_key="t", analysis_key="a",  # type: ignore[arg-type]
            speakers_key="s", previous_speakers_key="p", signals=None,
        )
    assert err.value.status_code == 503
    assert calls["n"] == 3
