"""Unit tests for Stage 8 worker execution, terminal StageRunner, and GET /stylized-panels."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from apps.api.config import Settings
from apps.api.dependencies import build_container
from apps.api.main import create_app
from apps.api.stylized_panels_dto import StylizedPanelsResponse
from apps.worker.config import WorkerSettings
from apps.worker.handoff import StageHandoff
from apps.worker.runner import TERMINAL_STAGE, StageRunner
from apps.worker.stages import stylize as stylize_mod
from apps.worker.stages.plan_parsing import parse_page_plan
from apps.worker.stages.stylize import run_stylize_stage
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import InMemoryStorageAdapter, InMemoryWorkflowAdapter
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.panel_stylizer import StubPanelStylizer
from packages.core.domain import (
    Job,
    JobState,
    StageMessage,
    StageName,
    StageRun,
    page_plan_to_dict,
)
from packages.core.errors import PanelStylizationError, PermanentStageError
from tests.unit.stylize_fixtures import (
    JOB_ID,
    PANEL_BUCKET,
    PRJ_ID,
    STORY_BUCKET,
    WORKING_BUCKET,
    WS_ID,
    assert_matches_stylized_schema,
    sample_page_plan,
    seed_stage8_inputs,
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


def test_run_stylize_stage_uploads_panels_and_validates_style() -> None:
    storage = InMemoryStorageAdapter()
    plan_key, _ = seed_stage8_inputs(storage)
    msg = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.STYLIZE,
        idempotency_key=f"{JOB_ID}:stylize",
        payload={"page_plan_key": plan_key, "style_preset": "halftone_pop"},
    )
    result = run_stylize_stage(
        msg,
        storage=storage,
        stylizer=StubPanelStylizer(),
        working_bucket=WORKING_BUCKET,
        story_bucket=STORY_BUCKET,
        panel_bucket=PANEL_BUCKET,
    )
    assert result.panel_count == 2 and result.placeholder_count == 1
    assert result.style_preset == "halftone_pop" and "/stylized/" in result.stylized_key

    bad = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.STYLIZE,
        idempotency_key=f"{JOB_ID}:stylize",
        payload={"page_plan_key": plan_key, "style_preset": "unknown"},
    )
    with pytest.raises(PermanentStageError, match="Invalid style_preset"):
        run_stylize_stage(
            bad,
            storage=storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )


def test_stylize_rejects_foreign_plan_and_frame_keys_without_downloading() -> None:
    storage = InMemoryStorageAdapter()
    foreign_plan = f"ws_evil/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.abc.v1.json"
    upload_json(storage, foreign_plan, page_plan_to_dict(sample_page_plan()))
    downloaded = _spy_downloads(storage)

    msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.STYLIZE,
        f"{JOB_ID}:stylize",
        {"page_plan_key": foreign_plan},
    )
    with pytest.raises(PermanentStageError, match="Invalid or missing page_plan_key"):
        run_stylize_stage(
            msg,
            storage=storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )
    assert foreign_plan not in downloaded

    bad_plan_dict = page_plan_to_dict(sample_page_plan(include_placeholder=False))
    bad_frame_key = f"ws_evil/{PRJ_ID}/working/{JOB_ID}/frames/frame_0001.jpg"
    bad_plan_dict["pages"][0]["panels"][0]["frame_object_key"] = bad_frame_key
    valid_plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.badframe.v1.json"
    upload_json(storage, valid_plan_key, bad_plan_dict)
    msg2 = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.STYLIZE,
        f"{JOB_ID}:stylize",
        {"page_plan_key": valid_plan_key},
    )
    with pytest.raises(PermanentStageError, match="Invalid frame_object_key"):
        run_stylize_stage(
            msg2,
            storage=storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )
    assert bad_frame_key not in downloaded


def test_parse_page_plan_rejects_corrupt_payload() -> None:
    with pytest.raises(PermanentStageError):
        parse_page_plan({"schema_version": "2.0", "pages": []})


def test_stage8_runner_completes_job_and_get_stylized_panels_endpoint() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    assert isinstance(container.workflow, InMemoryWorkflowAdapter)
    plan_key, _ = seed_stage8_inputs(container.storage)
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-stage8",
            state=JobState.RUNNING,
            stages=[StageRun(StageName.PLAN_PAGES, JobState.SUCCEEDED, output_key=plan_key)],
        )
    )
    client, headers = TestClient(create_app(container)), {"X-Workspace-Id": WS_ID}
    assert client.get(f"/v1/jobs/{JOB_ID}/stylized-panels", headers=headers).status_code == 409

    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        stylizer=StubPanelStylizer(),
    )
    runner.handle(
        StageMessage(
            JOB_ID,
            WS_ID,
            PRJ_ID,
            StageName.STYLIZE,
            f"{JOB_ID}:stylize",
            {"page_plan_key": plan_key},
        )
    )
    done = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert done is not None and done.state == JobState.RUNNING
    assert len(container.workflow.receive_messages(StageName.COMPOSE, max_messages=1)) == 1
    other = client.get(
        f"/v1/jobs/{JOB_ID}/stylized-panels", headers={"X-Workspace-Id": "ws_other"}
    )
    assert other.status_code == 404
    resp = client.get(f"/v1/jobs/{JOB_ID}/stylized-panels", headers=headers)
    assert resp.status_code == 200
    assert_matches_stylized_schema(resp.json())


def test_terminal_stage_pool_routing_and_visibility_timeout_guard() -> None:
    assert TERMINAL_STAGE == StageName.COMPOSE
    assert StageName.STYLIZE in stages_for_pool("media")
    assert StageName.STYLIZE in stages_for_pool("all")
    assert StageName.STYLIZE not in stages_for_pool("ai")
    with pytest.raises(ValidationError, match="worker_visibility_timeout_seconds"):
        WorkerSettings(
            media_probe_timeout_s=10,
            media_normalize_timeout_s=10,
            asr_timeout_s=10,
            media_analyze_timeout_s=10,
            stylizer_timeout_s=300,
            worker_visibility_timeout_seconds=359,
        )


def test_get_stylized_panels_500_for_foreign_missing_corrupt_and_dto() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    headers, client = {"X-Workspace-Id": WS_ID}, TestClient(create_app(container))
    downloaded = _spy_downloads(container.storage)

    foreign_key = "ws_other/prj/stylized/job_foreign/stylized.v1.json"
    missing_key = f"{WS_ID}/{PRJ_ID}/stylized/job_missing/stylized.1234567890ab.v1.json"
    corrupt_key = f"{WS_ID}/{PRJ_ID}/stylized/job_corrupt/stylized.1234567890ab.v1.json"
    upload_json(container.storage, corrupt_key, {"schema_version": "1.0", "bad": True})
    for jid, key in (
        ("job_foreign", foreign_key),
        ("job_missing", missing_key),
        ("job_corrupt", corrupt_key),
    ):
        container.jobs.create(
            Job(
                id=jid,
                workspace_id=WS_ID,
                project_id=PRJ_ID,
                idempotency_key=f"idem-{jid}",
                state=JobState.SUCCEEDED,
                stages=[StageRun(StageName.STYLIZE, JobState.SUCCEEDED, output_key=key)],
            )
        )
        assert client.get(f"/v1/jobs/{jid}/stylized-panels", headers=headers).status_code == 500
    assert foreign_key not in downloaded

    with pytest.raises(ValidationError):
        StylizedPanelsResponse.model_validate(json.loads('{"schema_version": "1.0"}'))


def test_parse_page_plan_allows_empty_beat_ids_and_rejects_unhashable_fields() -> None:
    data = page_plan_to_dict(sample_page_plan())
    data["pages"][0]["panels"][0]["beat_ids"] = []
    parsed = parse_page_plan(data)
    assert parsed.pages[0].panels[0].beat_ids == ()

    bad_dir = dict(data, reading_direction=[])
    with pytest.raises(PermanentStageError, match="reading_direction"):
        parse_page_plan(bad_dir)

    data["pages"][0]["panels"][0]["bubbles"] = [{"kind": [], "anchor": "top_left"}]
    with pytest.raises(PermanentStageError, match="bubble kind or anchor"):
        parse_page_plan(data)


def test_stylize_missing_upstream_plan_and_stage_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_storage = InMemoryStorageAdapter()
    missing_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.missing.v1.json"
    missing_msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.STYLIZE,
        f"{JOB_ID}:stylize",
        {"page_plan_key": missing_key},
    )
    with pytest.raises(PermanentStageError):
        run_stylize_stage(
            missing_msg,
            storage=empty_storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )

    storage = InMemoryStorageAdapter()
    plan_key, _ = seed_stage8_inputs(storage)
    ticks = iter([0.0, 0.1, 0.2, 0.4, 0.5, 2.0])
    monkeypatch.setattr(stylize_mod.time, "monotonic", lambda: next(ticks))
    msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.STYLIZE,
        f"{JOB_ID}:stylize",
        {"page_plan_key": plan_key},
    )
    with pytest.raises(PanelStylizationError, match="exceeded the configured time budget"):
        run_stylize_stage(
            msg,
            storage=storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
            timeout_seconds=1.0,
        )
    empty_plan = page_plan_to_dict(sample_page_plan())
    empty_plan["pages"] = []
    empty_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.empty.v1.json"
    upload_json(storage, empty_key, empty_plan)
    post_ticks = iter([0.0, 0.5, 2.0])
    monkeypatch.setattr(stylize_mod.time, "monotonic", lambda: next(post_ticks))
    empty_msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.STYLIZE,
        f"{JOB_ID}:stylize",
        {"page_plan_key": empty_key},
    )
    with pytest.raises(PanelStylizationError, match="exceeded the configured time budget"):
        run_stylize_stage(
            empty_msg,
            storage=storage,
            stylizer=StubPanelStylizer(),
            working_bucket=WORKING_BUCKET,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
            timeout_seconds=1.0,
        )


def test_handoff_resumes_plan_pages_to_stylize() -> None:
    workflow = InMemoryWorkflowAdapter()
    handoff = StageHandoff(workflow)
    plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.abc.v1.json"
    plan_run = StageRun(StageName.PLAN_PAGES, JobState.SUCCEEDED, output_key=plan_key)
    job = Job(
        id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        idempotency_key="idem-handoff",
        state=JobState.RUNNING,
        stages=[plan_run],
    )
    assert handoff.delivered(job, StageName.PLAN_PAGES) is False
    msg = StageMessage(JOB_ID, WS_ID, PRJ_ID, StageName.PLAN_PAGES, f"{JOB_ID}:plan", {})
    assert handoff.resume(job, plan_run, msg) is True
    assert len(workflow.enqueued) == 1
    assert workflow.enqueued[0].stage == StageName.STYLIZE
    payload = {k: v for k, v in workflow.enqueued[0].payload.items() if k != "_trace"}
    assert payload == {"page_plan_key": plan_key}
    job.stages.append(StageRun(StageName.STYLIZE, JobState.QUEUED))
    assert handoff.delivered(job, StageName.PLAN_PAGES) is True
