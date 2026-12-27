"""Unit tests for Stage 7 (`comixlab.ai.plan-pages`), PagePlannerPort, and GET /page-plan."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.api.page_plan_dto import PagePlanResponse
from apps.worker.runner import TERMINAL_STAGE, StageRunner
from apps.worker.stages.artifact_parsing import parse_story
from apps.worker.stages.plan_pages import run_plan_pages_stage
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import (
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.page_planner.adapter import (
    HeuristicPagePlanner,
    SinglePagePlanner,
    StubPagePlanner,
    build_page_planner,
)
from packages.adapters.page_planner.layout import (
    classify_bubble_kind,
    compute_crop_box,
    condense_dialogue,
    page_layout,
    place_bubble,
)
from packages.adapters.story_builder.adapter import HeuristicStoryBuilder
from packages.core.domain import (
    CandidateFrame,
    ConfirmedCharacter,
    FaceBox,
    Job,
    JobState,
    MediaAnalysisDocument,
    NormalizedRect,
    ShotBoundary,
    StageMessage,
    StageName,
    StageRun,
    StoryBeat,
    StoryDocument,
    StoryScene,
    StorySignals,
    StorySource,
    StoryTimeRange,
    page_plan_to_dict,
    story_document_to_dict,
)
from packages.core.errors import PermanentStageError

WS_ID = "ws_test"
PRJ_ID = "prj_test"
JOB_ID = "job_stage7"
STORY_BUCKET = "cxl-story-documents-dev"
SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "packages" / "schemas" / "page_plan.v1.json"
)


def _assert_matches_page_plan_schema(payload: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert set(payload.keys()) == set(schema["required"])
    PagePlanResponse.model_validate(payload)


def _sample_analysis() -> MediaAnalysisDocument:
    return MediaAnalysisDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        working_copy_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/video_normalized.mp4",
        cache_key="cache-a",
        analyzer_id="opencv:yunet",
        duration_ms=20_000,
        shots=(
            ShotBoundary("shot_001", 0, 10_000, ("frame_0001", "frame_0002")),
            ShotBoundary("shot_002", 10_000, 20_000, ("frame_0003", "frame_0004")),
        ),
        frames=(
            CandidateFrame(
                frame_id="frame_0001",
                timestamp_ms=1_500,
                shot_id="shot_001",
                object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0001.jpg",
                sharpness_score=140.0,
                width=1280,
                height=720,
                faces=(FaceBox(x=0.05, y=0.05, w=0.35, h=0.35, confidence=0.96),),
            ),
            CandidateFrame(
                frame_id="frame_0002",
                timestamp_ms=5_000,
                shot_id="shot_001",
                object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0002.jpg",
                sharpness_score=120.0,
                width=1280,
                height=720,
                faces=(FaceBox(x=640.0, y=100.0, w=320.0, h=240.0, confidence=0.91),),
            ),
            CandidateFrame(
                frame_id="frame_0003",
                timestamp_ms=12_000,
                shot_id="shot_002",
                object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0003.jpg",
                sharpness_score=165.0,
                width=1280,
                height=720,
                faces=(),
            ),
            CandidateFrame(
                frame_id="frame_0004",
                timestamp_ms=17_000,
                shot_id="shot_002",
                object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0004.jpg",
                sharpness_score=110.0,
                width=1280,
                height=720,
                faces=(),
            ),
        ),
    )


def _sample_story(beat_count: int = 4) -> StoryDocument:
    long_hinglish = (
        "हम आखिरकार स्टेशन पहुँच गए और बारिश शुरू होने से पहले आखिरी ट्रेन पकड़नी है "
        "वरना आज की पूरी यात्रा बेकार हो जाएगी yaar jaldi chalo!"
    )
    texts = [
        "We finally made it!",
        long_hinglish,
        "(quietly checking the map)",
        "The evening train pulled into the misty platform.",
        "HOLD ON!",
        "Next stop is Delhi Junction.",
        "Let's grab chai before boarding.",
        "All aboard!",
    ]
    beats: list[StoryBeat] = []
    for idx in range(beat_count):
        start_ms = idx * 2_500
        end_ms = start_ms + 2_000
        speaker = None if idx == 3 else f"char_{(idx % 2) + 1}"
        lang = "hi" if idx == 1 else "en"
        fids = (f"frame_{(idx % 4) + 1:04d}", "frame_0004") if idx < 4 else ()
        beats.append(
            StoryBeat(
                id=f"beat_{idx + 1:03d}",
                start_ms=start_ms,
                end_ms=end_ms,
                speaker=speaker,
                original_text=texts[idx % len(texts)],
                language=lang,
                confidence=0.92,
                candidate_frames=fids,
            )
        )
    mid = max(1, len(beats) // 2)
    scenes = (
        StoryScene(
            id="scene_001",
            summary="Arrival at the station",
            importance=0.95,
            reason="High importance opening",
            beats=tuple(beats[:mid]),
        ),
        StoryScene(
            id="scene_002",
            summary="Boarding the train",
            importance=0.60,
            reason="Follow-up action",
            beats=tuple(beats[mid:]),
        ),
    )
    return StoryDocument(
        source=StorySource(id=JOB_ID, duration_ms=20_000),
        characters=(
            ConfirmedCharacter("char_1", "Asha", ("Ash",)),
            ConfirmedCharacter("char_2", "Rohan", ()),
        ),
        signals=StorySignals(
            must_include=(StoryTimeRange(start_ms=15_000, end_ms=19_500, note="finale"),),
            must_exclude=(),
        ),
        scenes=scenes,
    )


def _upload_json(storage: InMemoryStorageAdapter, key: str, doc: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "doc.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        storage.upload_file(
            bucket=STORY_BUCKET, object_key=key, src_path=path, content_type="application/json"
        )


def _seed_stage7_inputs(
    storage: InMemoryStorageAdapter,
    *,
    beat_count: int = 4,
) -> tuple[str, str]:
    story_key = f"{WS_ID}/{PRJ_ID}/stories/{JOB_ID}/story.abcdef123456.v1.json"
    analysis_key = f"{WS_ID}/{PRJ_ID}/analysis/{JOB_ID}/analysis.v1.json"
    analysis = _sample_analysis()
    analysis_dict = {
        "schema_version": analysis.schema_version,
        "job_id": analysis.job_id,
        "workspace_id": analysis.workspace_id,
        "project_id": analysis.project_id,
        "working_copy_key": analysis.working_copy_key,
        "cache_key": analysis.cache_key,
        "analyzer_id": analysis.analyzer_id,
        "duration_ms": analysis.duration_ms,
        "shots": [
            {
                "shot_id": s.shot_id,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "candidate_frame_ids": list(s.candidate_frame_ids),
            }
            for s in analysis.shots
        ],
        "frames": [
            {
                "frame_id": f.frame_id,
                "timestamp_ms": f.timestamp_ms,
                "shot_id": f.shot_id,
                "object_key": f.object_key,
                "sharpness_score": f.sharpness_score,
                "width": f.width,
                "height": f.height,
                "faces": [
                    {
                        "x": b.x,
                        "y": b.y,
                        "w": b.w,
                        "h": b.h,
                        "confidence": b.confidence,
                    }
                    for b in f.faces
                ],
                "has_text_overlay": f.has_text_overlay,
            }
            for f in analysis.frames
        ],
    }
    _upload_json(storage, story_key, story_document_to_dict(_sample_story(beat_count=beat_count)))
    _upload_json(storage, analysis_key, analysis_dict)
    return story_key, analysis_key


def test_heuristic_planner_schema_face_avoidance_and_unicode_condensation() -> None:
    planner = HeuristicPagePlanner(max_panels_per_page=6, max_bubble_chars=80)
    res = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=_sample_story(beat_count=4),
        analysis=_sample_analysis(),
    )
    payload = page_plan_to_dict(res.document)
    _assert_matches_page_plan_schema(payload)
    assert res.planner_id == "heuristic"
    assert len(res.document.pages) == 1
    page = res.document.pages[0]
    assert page.layout_id == "grid_2x2_4"
    assert [p.reading_order for p in page.panels] == [1, 2, 3, 4]

    p1 = page.panels[0]
    assert p1.bubbles[0].anchor != "top_left"
    assert p1.bubbles[0].kind == "shout"
    assert p1.alternate_frame_ids == ("frame_0004",)

    b2 = page.panels[1].bubbles[0]
    assert len(b2.text) <= 80 and b2.text.endswith("…")
    assert "हम आखिरकार" in b2.original_text
    assert b2.language == "hi"

    assert page.panels[2].bubbles[0].kind == "whisper"
    assert page.panels[3].bubbles[0].kind == "caption"
    assert page.panels[3].bubbles[0].speaker is None


def test_target_pages_respects_must_include_and_sparse_content() -> None:
    planner = HeuristicPagePlanner(max_panels_per_page=2)
    res = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=_sample_story(beat_count=8),
        analysis=_sample_analysis(),
        target_pages=2,
    )
    assert len(res.document.pages) == 2
    selected_beats = [b for p in res.document.pages for pnl in p.panels for b in pnl.beat_ids]
    assert len(selected_beats) == 4
    assert "beat_007" in selected_beats and "beat_008" in selected_beats
    assert selected_beats == sorted(selected_beats)

    sparse = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=_sample_story(beat_count=2),
        analysis=_sample_analysis(),
        target_pages=5,
    )
    assert len(sparse.document.pages) == 2
    assert all(len(page.panels) == 1 for page in sparse.document.pages)


def test_layout_helpers_and_all_planner_backends() -> None:
    assert classify_bubble_kind(None, "Narration") == "caption"
    assert classify_bubble_kind("c1", "LOOK OUT!") == "shout"
    assert classify_bubble_kind("c1", "...shh") == "whisper"
    assert classify_bubble_kind("c1", "Hello there") == "speech"
    assert condense_dialogue("a   b   c", max_chars=20) == "a b c"
    assert condense_dialogue("word " * 30, max_chars=25).endswith("…")

    layout_id, boxes = page_layout(7)
    assert layout_id == "grid_2x4_7" and len(boxes) == 7
    assert page_layout(0) == ("empty_0", ())

    crop = compute_crop_box(_sample_analysis().frames[1])
    assert 0.0 <= crop.x <= 1.0 and 0.0 <= crop.y <= 1.0
    assert crop.x + crop.w <= 1.0001 and crop.y + crop.h <= 1.0001

    anchor, _ = place_bubble(
        (NormalizedRect(0.0, 0.0, 0.5, 0.4), NormalizedRect(0.5, 0.0, 0.5, 0.4)),
        [],
    )
    assert anchor.startswith("bottom_")

    for backend, expected_cls in (
        ("heuristic", HeuristicPagePlanner),
        ("single_page", SinglePagePlanner),
        ("stub", StubPagePlanner),
    ):
        built = build_page_planner(backend)
        assert isinstance(built, expected_cls)
        out = built.plan(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            story_key="s",
            analysis_key="a",
            story=_sample_story(beat_count=4),
            analysis=_sample_analysis(),
        )
        _assert_matches_page_plan_schema(page_plan_to_dict(out.document))


def test_run_plan_pages_stage_and_corrupt_input_errors() -> None:
    storage = InMemoryStorageAdapter()
    story_key, analysis_key = _seed_stage7_inputs(storage)
    msg = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.PLAN_PAGES,
        idempotency_key=f"{JOB_ID}:plan-pages",
        payload={"story_key": story_key, "analysis_key": analysis_key, "target_pages": 2},
    )
    result = run_plan_pages_stage(
        msg,
        storage=storage,
        page_planner=HeuristicPagePlanner(),
        story_bucket=STORY_BUCKET,
    )
    assert result.page_count == 2
    assert result.panel_count == 4
    assert result.bubble_count == 4
    assert "/page-plans/" in result.page_plan_key

    bad_target = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.PLAN_PAGES,
        idempotency_key=f"{JOB_ID}:plan-pages",
        payload={"story_key": story_key, "analysis_key": analysis_key, "target_pages": 0},
    )
    with pytest.raises(PermanentStageError):
        run_plan_pages_stage(
            bad_target,
            storage=storage,
            page_planner=HeuristicPagePlanner(),
            story_bucket=STORY_BUCKET,
        )

    cross_tenant = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.PLAN_PAGES,
        idempotency_key=f"{JOB_ID}:plan-pages",
        payload={
            "story_key": f"ws_evil/{PRJ_ID}/stories/{JOB_ID}/story.abc.v1.json",
            "analysis_key": analysis_key,
        },
    )
    with pytest.raises(PermanentStageError):
        run_plan_pages_stage(
            cross_tenant,
            storage=storage,
            page_planner=HeuristicPagePlanner(),
            story_bucket=STORY_BUCKET,
        )

    with pytest.raises(PermanentStageError):
        parse_story({"schema_version": "1.0", "source": None, "characters": [], "signals": {}})


def test_stage6_hands_off_to_stage7_and_get_page_plan_endpoint() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)
    story_key, analysis_key = _seed_stage7_inputs(container.storage)
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-stage7",
            state=JobState.RUNNING,
            stages=[
                StageRun(
                    stage=StageName.BUILD_STORY,
                    status=JobState.SUCCEEDED,
                    output_key=story_key,
                )
            ],
        )
    )
    client = TestClient(create_app(container))
    headers = {"X-Workspace-Id": WS_ID}

    assert client.get(f"/v1/jobs/{JOB_ID}/page-plan", headers=headers).status_code == 409

    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        story_builder=HeuristicStoryBuilder(),
        page_planner=HeuristicPagePlanner(),
    )
    runner.handle(
        StageMessage(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            stage=StageName.PLAN_PAGES,
            idempotency_key=f"{JOB_ID}:plan-pages",
            payload={"story_key": story_key, "analysis_key": analysis_key},
        )
    )
    done = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert done is not None and done.state == JobState.SUCCEEDED
    plan_stage = next(s for s in done.stages if s.stage == StageName.PLAN_PAGES)
    assert plan_stage.status == JobState.SUCCEEDED and plan_stage.error_code is None

    other_resp = client.get(
        f"/v1/jobs/{JOB_ID}/page-plan", headers={"X-Workspace-Id": "ws_other"}
    )
    assert other_resp.status_code == 404

    resp = client.get(f"/v1/jobs/{JOB_ID}/page-plan", headers=headers)
    assert resp.status_code == 200
    _assert_matches_page_plan_schema(resp.json())

    assert TERMINAL_STAGE == StageName.PLAN_PAGES
    assert StageName.PLAN_PAGES in stages_for_pool("ai")
    assert StageName.PLAN_PAGES in stages_for_pool("all")
    assert StageName.PLAN_PAGES not in stages_for_pool("media")


def test_get_page_plan_returns_500_for_invalid_key_missing_blob_or_corrupt_json() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    headers = {"X-Workspace-Id": WS_ID}
    client = TestClient(create_app(container))

    container.jobs.create(
        Job(
            id="job_bad_key",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-bad-key",
            state=JobState.SUCCEEDED,
            stages=[
                StageRun(
                    stage=StageName.PLAN_PAGES,
                    status=JobState.SUCCEEDED,
                    output_key="ws_other/prj/page-plans/job_bad_key/page_plan.v1.json",
                )
            ],
        )
    )
    assert client.get("/v1/jobs/job_bad_key/page-plan", headers=headers).status_code == 500

    missing_key = f"{WS_ID}/{PRJ_ID}/page-plans/job_missing/page_plan.1234567890ab.v1.json"
    container.jobs.create(
        Job(
            id="job_missing",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-missing",
            state=JobState.SUCCEEDED,
            stages=[
                StageRun(
                    stage=StageName.PLAN_PAGES,
                    status=JobState.SUCCEEDED,
                    output_key=missing_key,
                )
            ],
        )
    )
    assert client.get("/v1/jobs/job_missing/page-plan", headers=headers).status_code == 500

    corrupt_key = f"{WS_ID}/{PRJ_ID}/page-plans/job_corrupt/page_plan.1234567890ab.v1.json"
    _upload_json(container.storage, corrupt_key, {"schema_version": "1.0", "bad": True})
    container.jobs.create(
        Job(
            id="job_corrupt",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-corrupt",
            state=JobState.SUCCEEDED,
            stages=[
                StageRun(
                    stage=StageName.PLAN_PAGES,
                    status=JobState.SUCCEEDED,
                    output_key=corrupt_key,
                )
            ],
        )
    )
    assert client.get("/v1/jobs/job_corrupt/page-plan", headers=headers).status_code == 500
