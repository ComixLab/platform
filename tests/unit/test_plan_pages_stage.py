"""Unit tests for Stage 7 worker execution, StageRunner terminal state, and GET /page-plan."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.api.page_plan_dto import PagePlanResponse
from apps.worker.runner import StageRunner
from apps.worker.stages.artifact_parsing import parse_story
from apps.worker.stages.plan_pages import run_plan_pages_stage
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import InMemoryStorageAdapter, InMemoryWorkflowAdapter
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.page_planner.adapter import HeuristicPagePlanner
from packages.adapters.story_builder.adapter import HeuristicStoryBuilder
from packages.core.domain import (
    Job,
    JobState,
    StageMessage,
    StageName,
    StageRun,
    page_plan_to_dict,
    story_document_to_dict,
)
from packages.core.errors import PermanentStageError
from tests.unit.page_plan_fixtures import (
    JOB_ID,
    PRJ_ID,
    STORY_BUCKET,
    WS_ID,
    assert_matches_page_plan_schema,
    sample_analysis,
    sample_story,
    seed_stage7_inputs,
    upload_json,
)


def _spy_downloads(storage: InMemoryStorageAdapter) -> list[str]:
    downloaded: list[str] = []
    orig_download = storage.download_file

    def _spy(*, bucket: str, object_key: str, dest_path: Path) -> int:
        downloaded.append(object_key)
        return orig_download(bucket=bucket, object_key=object_key, dest_path=dest_path)

    storage.download_file = _spy  # type: ignore[method-assign]
    return downloaded


def test_run_plan_pages_stage_succeeds_and_rejects_invalid_target_pages() -> None:
    storage = InMemoryStorageAdapter()
    story_key, analysis_key = seed_stage7_inputs(storage)
    msg = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.PLAN_PAGES,
        idempotency_key=f"{JOB_ID}:plan-pages",
        payload={"story_key": story_key, "analysis_key": analysis_key, "target_pages": 2},
    )
    result = run_plan_pages_stage(
        msg, storage=storage, page_planner=HeuristicPagePlanner(), story_bucket=STORY_BUCKET
    )
    assert result.page_count == 2 and result.panel_count == 4 and result.bubble_count == 4
    assert "/page-plans/" in result.page_plan_key

    for payload_tp, default_tp in ((0, None), (None, 0)):
        bad = StageMessage(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            stage=StageName.PLAN_PAGES,
            idempotency_key=f"{JOB_ID}:plan-pages",
            payload={
                "story_key": story_key,
                "analysis_key": analysis_key,
                "target_pages": payload_tp,
            },
        )
        with pytest.raises(PermanentStageError, match="Invalid target_pages"):
            run_plan_pages_stage(
                bad,
                storage=storage,
                page_planner=HeuristicPagePlanner(),
                story_bucket=STORY_BUCKET,
                default_target_pages=default_tp,
            )


def test_worker_rejects_foreign_story_key_without_downloading_and_corrupt_story() -> None:
    storage = InMemoryStorageAdapter()
    _, analysis_key = seed_stage7_inputs(storage)
    foreign_story = f"ws_evil/{PRJ_ID}/stories/{JOB_ID}/story.abc.v1.json"
    upload_json(storage, foreign_story, story_document_to_dict(sample_story(beat_count=2)))
    downloaded = _spy_downloads(storage)

    msg = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.PLAN_PAGES,
        idempotency_key=f"{JOB_ID}:plan-pages",
        payload={"story_key": foreign_story, "analysis_key": analysis_key},
    )
    with pytest.raises(PermanentStageError, match="Invalid or missing story_key"):
        run_plan_pages_stage(
            msg, storage=storage, page_planner=HeuristicPagePlanner(), story_bucket=STORY_BUCKET
        )
    assert foreign_story not in downloaded

    with pytest.raises(PermanentStageError):
        parse_story({"schema_version": "1.0", "source": None, "characters": [], "signals": {}})


def test_stage7_runner_hands_off_to_stylize_and_get_page_plan_endpoint() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)
    story_key, analysis_key = seed_stage7_inputs(container.storage)
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-stage7",
            state=JobState.RUNNING,
            stages=[StageRun(StageName.BUILD_STORY, JobState.SUCCEEDED, output_key=story_key)],
        )
    )
    client, headers = TestClient(create_app(container)), {"X-Workspace-Id": WS_ID}
    assert client.get(f"/v1/jobs/{JOB_ID}/page-plan", headers=headers).status_code == 409

    runner = StageRunner(
        jobs=container.jobs, workflow=container.workflow, storage=container.storage,
        media=FFmpegMediaAdapter(), story_builder=HeuristicStoryBuilder(),
        page_planner=HeuristicPagePlanner(),
    )
    runner.handle(StageMessage(
        JOB_ID, WS_ID, PRJ_ID, StageName.PLAN_PAGES, f"{JOB_ID}:plan-pages",
        {"story_key": story_key, "analysis_key": analysis_key},
    ))
    updated = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert updated is not None and updated.state == JobState.RUNNING
    enqueued = container.workflow.receive_messages(StageName.STYLIZE, max_messages=1)
    assert len(enqueued) == 1
    assert "/page-plans/" in str(enqueued[0].message.payload.get("page_plan_key"))
    other = client.get(f"/v1/jobs/{JOB_ID}/page-plan", headers={"X-Workspace-Id": "ws_other"})
    assert other.status_code == 404
    resp = client.get(f"/v1/jobs/{JOB_ID}/page-plan", headers=headers)
    assert resp.status_code == 200
    assert_matches_page_plan_schema(resp.json())


def test_stage7_pool_routing() -> None:
    assert StageName.PLAN_PAGES in stages_for_pool("ai")
    assert StageName.PLAN_PAGES in stages_for_pool("all")
    assert StageName.PLAN_PAGES not in stages_for_pool("media")


def test_get_page_plan_rejects_foreign_key_without_downloading() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    foreign_plan = "ws_other/prj/page-plans/job_bad_key/page_plan.v1.json"
    sample = HeuristicPagePlanner().plan(
        job_id="job_bad_key",
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=sample_story(beat_count=1),
        analysis=sample_analysis(),
    )
    upload_json(container.storage, foreign_plan, page_plan_to_dict(sample.document))
    downloaded = _spy_downloads(container.storage)
    container.jobs.create(
        Job(
            id="job_bad_key",
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-bad-key",
            state=JobState.SUCCEEDED,
            stages=[StageRun(StageName.PLAN_PAGES, JobState.SUCCEEDED, output_key=foreign_plan)],
        )
    )
    client = TestClient(create_app(container))
    resp = client.get("/v1/jobs/job_bad_key/page-plan", headers={"X-Workspace-Id": WS_ID})
    assert resp.status_code == 500
    assert foreign_plan not in downloaded


def test_get_page_plan_returns_500_for_missing_or_corrupt_and_dto_enforces_schema() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    headers, client = {"X-Workspace-Id": WS_ID}, TestClient(create_app(container))

    missing_key = f"{WS_ID}/{PRJ_ID}/page-plans/job_missing/page_plan.1234567890ab.v1.json"
    corrupt_key = f"{WS_ID}/{PRJ_ID}/page-plans/job_corrupt/page_plan.1234567890ab.v1.json"
    upload_json(container.storage, corrupt_key, {"schema_version": "1.0", "bad": True})
    for jid, key in (("job_missing", missing_key), ("job_corrupt", corrupt_key)):
        container.jobs.create(
            Job(
                id=jid,
                workspace_id=WS_ID,
                project_id=PRJ_ID,
                idempotency_key=f"idem-{jid}",
                state=JobState.SUCCEEDED,
                stages=[StageRun(StageName.PLAN_PAGES, JobState.SUCCEEDED, output_key=key)],
            )
        )
        assert client.get(f"/v1/jobs/{jid}/page-plan", headers=headers).status_code == 500

    valid = page_plan_to_dict(
        HeuristicPagePlanner()
        .plan(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            story_key="s",
            analysis_key="a",
            story=sample_story(beat_count=1),
            analysis=sample_analysis(),
        )
        .document
    )
    with pytest.raises(ValidationError):
        PagePlanResponse.model_validate({k: v for k, v in valid.items() if k != "target_pages"})
    bad_beat = json.loads(json.dumps(valid))
    bad_beat["pages"][0]["panels"][0]["beat_ids"] = [""]
    with pytest.raises(ValidationError):
        PagePlanResponse.model_validate(bad_beat)
