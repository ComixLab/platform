"""Unit and API integration tests for Stage 5 (comixlab.ai.identify-speakers)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.worker.handlers import StageSettings
from apps.worker.runner import StageRunner
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryProjectRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.speaker_diarization.adapter import (
    PauseTurnDiarizer,
    SingleSpeakerDiarizer,
    StubSpeakerDiarizer,
    build_diarizer,
)
from packages.core.domain import (
    CandidateFrame,
    FaceBox,
    Job,
    JobState,
    MediaAnalysisDocument,
    MediaNormalizeOutput,
    MediaProbe,
    Project,
    ShotBoundary,
    StageMessage,
    StageName,
    StageRun,
    TranscriptDocument,
    TranscriptSegment,
    TranscriptWord,
)
from packages.core.errors import PermanentStageError

STORY_BUCKET = "cxl-story-documents-dev"
TRANSCRIPT_KEY = "ws_1/prj_1/transcripts/job_1/transcript.v1.json"
ANALYSIS_KEY = "ws_1/prj_1/analysis/job_1/analysis.v1.json"
SPEAKERS_KEY = "ws_1/prj_1/speakers/job_1/speakers.v1.json"
SCHEMA_PATH = Path("packages/schemas/speakers.v1.json")


class _DummyMediaProcessor:
    def probe(self, src_path: Path) -> MediaProbe:
        del src_path
        raise AssertionError("probe should not be called")

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        del src_path, video_out, audio_out, target_fps
        raise AssertionError("normalize should not be called")


def _sample_transcript_dict() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "job_id": "job_1",
        "workspace_id": "ws_1",
        "project_id": "prj_1",
        "audio_key": "ws_1/prj_1/working/job_1/audio_16k_mono.wav",
        "language": "en",
        "language_probability": 0.96,
        "duration_ms": 8000,
        "model_name": "Systran/faster-whisper-small",
        "segments": [
            {
                "id": 0,
                "start_ms": 0,
                "end_ms": 1800,
                "text": "We finally made it to the summit!",
                "words": [
                    {"word": "We", "start_ms": 0, "end_ms": 300, "probability": 0.99},
                ],
                "avg_logprob": -0.2,
                "no_speech_prob": 0.01,
            },
            {
                "id": 1,
                "start_ms": 3500,
                "end_ms": 5400,
                "text": "Look at that view across the valley.",
                "words": [
                    {"word": "Look", "start_ms": 3500, "end_ms": 3900, "probability": 0.98},
                ],
                "avg_logprob": -0.18,
                "no_speech_prob": 0.02,
            },
        ],
    }


def _sample_analysis_dict() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "job_id": "job_1",
        "workspace_id": "ws_1",
        "project_id": "prj_1",
        "working_copy_key": "ws_1/prj_1/working/job_1/video_normalized.mp4",
        "cache_key": "a" * 64,
        "analyzer_id": "opencv_yunet_v1",
        "duration_ms": 8000,
        "shots": [
            {
                "shot_id": "shot_0001",
                "start_ms": 0,
                "end_ms": 3000,
                "candidate_frame_ids": ["frame_0001"],
            },
            {
                "shot_id": "shot_0002",
                "start_ms": 3000,
                "end_ms": 8000,
                "candidate_frame_ids": ["frame_0002"],
            },
        ],
        "frames": [
            {
                "frame_id": "frame_0001",
                "timestamp_ms": 900,
                "shot_id": "shot_0001",
                "object_key": "ws_1/prj_1/working/job_1/frames/frame_0001.jpg",
                "sharpness_score": 140.0,
                "width": 1280,
                "height": 720,
                "faces": [{"x": 0.2, "y": 0.2, "w": 0.2, "h": 0.3, "confidence": 0.91}],
                "has_text_overlay": None,
            },
            {
                "frame_id": "frame_0002",
                "timestamp_ms": 4200,
                "shot_id": "shot_0002",
                "object_key": "ws_1/prj_1/working/job_1/frames/frame_0002.jpg",
                "sharpness_score": 180.0,
                "width": 1280,
                "height": 720,
                "faces": [],
                "has_text_overlay": None,
            },
        ],
    }


def _validate_speakers_schema(doc: dict[str, Any]) -> None:
    """Validate every key, type, bound, and additionalProperties rule in speakers.v1.json."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert set(doc.keys()) == set(schema["required"])
    assert doc["schema_version"] == "1.0"
    assert doc["status"] in {"awaiting_confirmation", "confirmed"}
    assert isinstance(doc["cache_key"], str) and len(doc["cache_key"]) == 64
    for field in ("job_id", "workspace_id", "project_id", "transcript_key", "analysis_key"):
        assert isinstance(doc[field], str) and len(doc[field]) >= 1
    assert isinstance(doc["diarizer_id"], str) and len(doc["diarizer_id"]) >= 1
    assert doc["confirmed_at"] is None or (
        isinstance(doc["confirmed_at"], str) and len(doc["confirmed_at"]) >= 1
    )

    spk_req = set(schema["properties"]["speakers"]["items"]["required"])
    for spk in doc["speakers"]:
        assert set(spk.keys()) == spk_req
        assert isinstance(spk["speaker_id"], str) and spk["speaker_id"]
        assert isinstance(spk["suggested_name"], str) and spk["suggested_name"]
        assert isinstance(spk["segment_count"], int) and spk["segment_count"] >= 0
        assert isinstance(spk["total_duration_ms"], int) and spk["total_duration_ms"] >= 0
        assert isinstance(spk["sample_text"], str)
        assert isinstance(spk["sample_start_ms"], int) and spk["sample_start_ms"] >= 0
        assert isinstance(spk["sample_end_ms"], int) and spk["sample_end_ms"] >= 0
        assert spk["sample_frame_id"] is None or isinstance(spk["sample_frame_id"], str)

    turn_req = set(schema["properties"]["turns"]["items"]["required"])
    for turn in doc["turns"]:
        assert set(turn.keys()) == turn_req
        assert isinstance(turn["segment_id"], int) and turn["segment_id"] >= 0
        assert isinstance(turn["start_ms"], int) and turn["start_ms"] >= 0
        assert isinstance(turn["end_ms"], int) and turn["end_ms"] >= 0
        assert isinstance(turn["speaker_id"], str) and turn["speaker_id"]
        assert isinstance(turn["text"], str)
        assert isinstance(turn["confidence"], (int, float))
        assert 0.0 <= float(turn["confidence"]) <= 1.0

    for char in doc["characters"]:
        assert set(char.keys()) == {"id", "name", "aliases"}
        assert isinstance(char["id"], str) and char["id"]
        assert isinstance(char["name"], str) and char["name"]
        assert isinstance(char["aliases"], list)
        assert all(isinstance(a, str) for a in char["aliases"])

    for mapping in doc["mappings"]:
        assert set(mapping.keys()) == {"speaker_id", "character_id"}
        assert isinstance(mapping["speaker_id"], str) and mapping["speaker_id"]
        cid = mapping["character_id"]
        assert cid is None or (isinstance(cid, str) and len(cid) >= 1)


def _seed_job(jobs: InMemoryJobRepository) -> Job:
    return jobs.create(
        Job(
            id="job_1",
            workspace_id="ws_1",
            project_id="prj_1",
            idempotency_key="idem_1",
            state=JobState.RUNNING,
            stages=[
                StageRun(StageName.VALIDATE, status=JobState.SUCCEEDED, attempt=1),
                StageRun(StageName.NORMALIZE, status=JobState.SUCCEEDED, attempt=1),
                StageRun(StageName.TRANSCRIBE, status=JobState.SUCCEEDED, attempt=1),
                StageRun(StageName.ANALYZE, status=JobState.SUCCEEDED, attempt=1),
                StageRun(StageName.IDENTIFY_SPEAKERS),
            ],
        )
    )


def _seed_storage(storage: InMemoryStorageAdapter) -> None:
    storage.put_bytes(
        bucket=STORY_BUCKET,
        object_key=TRANSCRIPT_KEY,
        data=json.dumps(_sample_transcript_dict()).encode("utf-8"),
    )
    storage.put_bytes(
        bucket=STORY_BUCKET,
        object_key=ANALYSIS_KEY,
        data=json.dumps(_sample_analysis_dict()).encode("utf-8"),
    )


def test_pause_turn_diarizer_splits_speakers_and_uses_character_notes() -> None:
    transcript = TranscriptDocument(
        schema_version="1.0",
        job_id="job_1",
        workspace_id="ws_1",
        project_id="prj_1",
        audio_key="audio.wav",
        language="hi",
        language_probability=0.9,
        duration_ms=8000,
        model_name="small",
        segments=(
            TranscriptSegment(
                id=0,
                start_ms=0,
                end_ms=1500,
                text="नमस्ते दोस्तों!",
                words=(TranscriptWord("नमस्ते", 0, 700, 0.95),),
            ),
            TranscriptSegment(
                id=1,
                start_ms=3200,
                end_ms=5000,
                text="स्वागत है!",
                words=(TranscriptWord("स्वागत", 3200, 3900, 0.94),),
            ),
        ),
    )
    analysis = MediaAnalysisDocument(
        schema_version="1.0",
        job_id="job_1",
        workspace_id="ws_1",
        project_id="prj_1",
        working_copy_key="video.mp4",
        cache_key="b" * 64,
        analyzer_id="opencv_yunet_v1",
        duration_ms=8000,
        shots=(
            ShotBoundary("shot_0001", 0, 3000, ("frame_0001",)),
            ShotBoundary("shot_0002", 3000, 8000, ("frame_0002",)),
        ),
        frames=(
            CandidateFrame(
                frame_id="frame_0001",
                timestamp_ms=800,
                shot_id="shot_0001",
                object_key="f1.jpg",
                sharpness_score=120.0,
                width=1280,
                height=720,
                faces=(FaceBox(0.1, 0.1, 0.2, 0.2, 0.9),),
            ),
            CandidateFrame(
                frame_id="frame_0002",
                timestamp_ms=4000,
                shot_id="shot_0002",
                object_key="f2.jpg",
                sharpness_score=150.0,
                width=1280,
                height=720,
                faces=(),
            ),
        ),
    )

    result = PauseTurnDiarizer(pause_threshold_ms=1200, max_speakers=2).diarize(
        transcript=transcript,
        analysis=analysis,
        character_notes="आरव: host\nMeera: co-host",
    )

    assert result.diarizer_id == "pause_heuristic_v1"
    assert len(result.speakers) == 2
    assert result.speakers[0].speaker_id == "spk_0"
    assert result.speakers[0].suggested_name == "आरव"
    assert result.speakers[0].sample_frame_id == "frame_0001"
    assert result.speakers[1].speaker_id == "spk_1"
    assert result.speakers[1].suggested_name == "Meera"
    assert result.speakers[1].sample_frame_id == "frame_0002"


def test_single_speaker_diarizer_and_factory() -> None:
    assert isinstance(build_diarizer("single_speaker"), SingleSpeakerDiarizer)
    assert isinstance(build_diarizer("pause_heuristic"), PauseTurnDiarizer)
    assert isinstance(build_diarizer("stub"), StubSpeakerDiarizer)


def test_identify_speakers_stage_transitions_job_to_waiting_for_user(tmp_path: Path) -> None:
    jobs = InMemoryJobRepository()
    projects = InMemoryProjectRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    projects.create(
        Project(
            id="prj_1",
            workspace_id="ws_1",
            title="Mountain Vlog",
            rights_attested=True,
            rights_attestation_version="2026-12-24",
            character_notes="Aarav: narrator\nMaya: friend",
        )
    )
    _seed_job(jobs)
    _seed_storage(storage)

    runner = StageRunner(
        jobs=jobs,
        projects=projects,
        workflow=workflow,
        storage=storage,
        media=_DummyMediaProcessor(),
        diarizer=PauseTurnDiarizer(),
        settings=StageSettings(story_bucket=STORY_BUCKET),
    )
    msg = StageMessage(
        job_id="job_1",
        workspace_id="ws_1",
        project_id="prj_1",
        stage=StageName.IDENTIFY_SPEAKERS,
        idempotency_key="job_1:identify-speakers",
        payload={"transcript_key": TRANSCRIPT_KEY, "analysis_key": ANALYSIS_KEY},
    )
    runner.handle(msg)

    updated = jobs.get(workspace_id="ws_1", job_id="job_1")
    assert updated is not None
    assert updated.state == JobState.WAITING_FOR_USER
    stage = updated.stages[4]
    assert stage.status == JobState.WAITING_FOR_USER
    assert stage.output_key is not None
    assert stage.output_key.startswith("ws_1/prj_1/speakers/job_1/speakers.")
    assert stage.output_key.endswith(".v1.json")
    assert stage.attempt == 1

    out_path = tmp_path / "speakers.v1.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=stage.output_key, dest_path=out_path)
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_speakers_schema(doc)
    assert doc["status"] == "awaiting_confirmation"
    assert [s["suggested_name"] for s in doc["speakers"]] == ["Aarav", "Maya"]

    # Idempotent redelivery while WAITING_FOR_USER must not re-run or bump attempt.
    runner.handle(msg)
    rechecked = jobs.get(workspace_id="ws_1", job_id="job_1")
    assert rechecked is not None
    assert rechecked.state == JobState.WAITING_FOR_USER
    assert rechecked.stages[4].attempt == 1


def test_identify_speakers_rejects_cross_tenant_keys() -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    storage = InMemoryStorageAdapter()
    _seed_job(jobs)

    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=_DummyMediaProcessor(),
        diarizer=StubSpeakerDiarizer(),
        settings=StageSettings(story_bucket=STORY_BUCKET),
    )
    with pytest.raises(PermanentStageError, match="transcript_key"):
        runner.handle(
            StageMessage(
                job_id="job_1",
                workspace_id="ws_1",
                project_id="prj_1",
                stage=StageName.IDENTIFY_SPEAKERS,
                idempotency_key="job_1:identify-speakers",
                payload={
                    "transcript_key": "ws_other/prj_1/transcripts/job_1/transcript.v1.json",
                    "analysis_key": ANALYSIS_KEY,
                },
            )
        )


def test_api_get_and_confirm_speakers_end_to_end(tmp_path: Path) -> None:
    container = build_container(Settings(env="test", media_story_bucket=STORY_BUCKET))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.jobs, InMemoryJobRepository)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)

    _seed_job(container.jobs)
    _seed_storage(container.storage)

    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=_DummyMediaProcessor(),
        diarizer=PauseTurnDiarizer(),
        settings=StageSettings(story_bucket=STORY_BUCKET),
    )
    runner.handle(
        StageMessage(
            job_id="job_1",
            workspace_id="ws_1",
            project_id="prj_1",
            stage=StageName.IDENTIFY_SPEAKERS,
            idempotency_key="job_1:identify-speakers",
            payload={"transcript_key": TRANSCRIPT_KEY, "analysis_key": ANALYSIS_KEY},
        )
    )

    app = create_app(container=container)
    client = TestClient(app)
    headers = {"X-Workspace-Id": "ws_1"}

    # Tenant isolation: another workspace gets 404.
    other = client.get(
        "/v1/jobs/job_1/speakers",
        headers={"X-Workspace-Id": "ws_2"},
    )
    assert other.status_code == 404

    # Fetch detected speakers while waiting_for_user.
    get_res = client.get("/v1/jobs/job_1/speakers", headers=headers)
    assert get_res.status_code == 200
    body = get_res.json()
    assert body["status"] == "awaiting_confirmation"
    assert len(body["speakers"]) == 2

    # Reject unknown character_id in mapping.
    bad_char = client.post(
        "/v1/jobs/job_1/confirm-speakers",
        headers=headers,
        json={
            "characters": [{"id": "c1", "name": "Aarav", "aliases": []}],
            "mappings": [{"speaker_id": "spk_0", "character_id": "c99"}],
        },
    )
    assert bad_char.status_code == 400

    # Reject unknown speaker_id in mapping.
    bad_spk = client.post(
        "/v1/jobs/job_1/confirm-speakers",
        headers=headers,
        json={
            "characters": [{"id": "c1", "name": "Aarav", "aliases": []}],
            "mappings": [{"speaker_id": "spk_99", "character_id": "c1"}],
        },
    )
    assert bad_spk.status_code == 400

    # Reject a body that leaves a detected speaker without an explicit decision.
    missing = client.post(
        "/v1/jobs/job_1/confirm-speakers",
        headers=headers,
        json={
            "characters": [{"id": "c1", "name": "Aarav", "aliases": []}],
            "mappings": [{"speaker_id": "spk_0", "character_id": "c1"}],
        },
    )
    assert missing.status_code == 400
    assert "spk_1" in missing.json()["detail"]

    # Valid confirmation (map spk_0 -> c1, spk_1 -> None narrator).
    confirm_res = client.post(
        "/v1/jobs/job_1/confirm-speakers",
        headers=headers,
        json={
            "characters": [{"id": "c1", "name": "Aarav", "aliases": ["Host"]}],
            "mappings": [
                {"speaker_id": "spk_0", "character_id": "c1"},
                {"speaker_id": "spk_1", "character_id": None},
            ],
        },
    )
    assert confirm_res.status_code == 200
    confirmed_job = confirm_res.json()
    assert confirmed_job["state"] == "running"

    # Re-confirming an already confirmed job returns 409 Conflict.
    again = client.post(
        "/v1/jobs/job_1/confirm-speakers",
        headers=headers,
        json={
            "characters": [{"id": "c1", "name": "Aarav", "aliases": []}],
            "mappings": [
                {"speaker_id": "spk_0", "character_id": "c1"},
                {"speaker_id": "spk_1", "character_id": None},
            ],
        },
    )
    assert again.status_code == 409

    # Persisted speakers.v1.json matches schema and records confirmation.
    confirmed_stage = next(
        s for s in confirmed_job["stages"] if s["stage"] == StageName.IDENTIFY_SPEAKERS.value
    )
    assert confirmed_stage["output_key"].startswith("ws_1/prj_1/speakers/job_1/speakers.confirmed.")
    out_path = tmp_path / "confirmed_speakers.v1.json"
    container.storage.download_file(
        bucket=STORY_BUCKET, object_key=confirmed_stage["output_key"], dest_path=out_path
    )
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    _validate_speakers_schema(saved)
    assert saved["status"] == "confirmed"
    assert saved["confirmed_at"] is not None
    assert saved["characters"] == [{"id": "c1", "name": "Aarav", "aliases": ["Host"]}]
    assert saved["mappings"] == [
        {"speaker_id": "spk_0", "character_id": "c1"},
        {"speaker_id": "spk_1", "character_id": None},
    ]


def test_ai_pool_includes_identify_speakers() -> None:
    assert StageName.IDENTIFY_SPEAKERS in stages_for_pool("ai")
    assert StageName.IDENTIFY_SPEAKERS in stages_for_pool("all")
    assert StageName.IDENTIFY_SPEAKERS not in stages_for_pool("media")


def test_parse_suggested_names_preserves_devanagari_and_accented_unicode() -> None:
    diarizer = PauseTurnDiarizer(pause_threshold_ms=500, max_speakers=3)
    transcript = TranscriptDocument(
        schema_version="1.0",
        job_id="job_u",
        workspace_id="ws_1",
        project_id="prj_1",
        audio_key="ws_1/prj_1/working/job_u/audio_16k.wav",
        language="hi",
        language_probability=0.95,
        duration_ms=9000,
        model_name="small",
        segments=(
            TranscriptSegment(id=0, start_ms=0, end_ms=1000, text="Namaste", words=()),
            TranscriptSegment(id=1, start_ms=2500, end_ms=3500, text="Bonjour", words=()),
            TranscriptSegment(id=2, start_ms=5000, end_ms=6000, text="Hello", words=()),
        ),
    )
    result = diarizer.diarize(
        transcript=transcript,
        character_notes="मीरा: host\nÉmile: guest\nअमित: friend",
    )
    assert [s.suggested_name for s in result.speakers] == ["मीरा", "Émile", "अमित"]


def test_validate_speakers_schema_rejects_invalid_bounds() -> None:
    bad_turn = {
        "schema_version": "1.0",
        "job_id": "job_1",
        "workspace_id": "ws_1",
        "project_id": "prj_1",
        "transcript_key": TRANSCRIPT_KEY,
        "analysis_key": ANALYSIS_KEY,
        "cache_key": "a" * 64,
        "diarizer_id": "stub",
        "status": "awaiting_confirmation",
        "speakers": [],
        "turns": [
            {
                "segment_id": 0,
                "start_ms": -1,
                "end_ms": 100,
                "speaker_id": "spk_0",
                "text": "hi",
                "confidence": 2.0,
            }
        ],
        "characters": [],
        "mappings": [],
        "confirmed_at": None,
    }
    with pytest.raises(AssertionError):
        _validate_speakers_schema(bad_turn)


def _waiting_container(speakers_bytes: bytes) -> tuple[TestClient, str]:
    container = build_container(Settings(env="test", media_story_bucket=STORY_BUCKET))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    key = "ws_1/prj_1/speakers/job_1/speakers.abc123abc123.v1.json"
    container.storage.put_bytes(bucket=STORY_BUCKET, object_key=key, data=speakers_bytes)
    container.jobs.create(
        Job(
            id="job_1",
            workspace_id="ws_1",
            project_id="prj_1",
            idempotency_key="idem_1",
            state=JobState.WAITING_FOR_USER,
            stages=[
                StageRun(
                    StageName.IDENTIFY_SPEAKERS,
                    status=JobState.WAITING_FOR_USER,
                    attempt=1,
                    output_key=key,
                )
            ],
        )
    )
    return TestClient(create_app(container=container)), key


def test_confirm_speakers_with_zero_detected_speakers_accepts_empty_body() -> None:
    doc = {
        "status": "awaiting_confirmation",
        "diarizer_id": "stub",
        "speakers": [],
        "characters": [],
        "mappings": [],
        "confirmed_at": None,
        "transcript_key": TRANSCRIPT_KEY,
        "analysis_key": ANALYSIS_KEY,
    }
    client, _ = _waiting_container(json.dumps(doc).encode("utf-8"))
    res = client.post(
        "/v1/jobs/job_1/confirm-speakers", headers={"X-Workspace-Id": "ws_1"}, json={}
    )
    assert res.status_code == 200
    assert res.json()["state"] == "running"


@pytest.mark.parametrize("payload", [b"", b"{not json", b"\xff\xfe"])
def test_speakers_endpoints_return_clear_500_for_corrupt_artifact(payload: bytes) -> None:
    client, _ = _waiting_container(payload)
    headers = {"X-Workspace-Id": "ws_1"}
    get_res = client.get("/v1/jobs/job_1/speakers", headers=headers)
    assert get_res.status_code == 500
    assert get_res.json()["detail"] == "Speakers artifact is corrupt"
    post_res = client.post("/v1/jobs/job_1/confirm-speakers", headers=headers, json={})
    assert post_res.status_code == 500
