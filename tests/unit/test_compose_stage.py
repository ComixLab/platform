"""Unit tests for Stage 9 (comixlab.render.compose) stage runner, handoff, and API endpoint."""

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
from apps.worker.runner import TERMINAL_STAGE, StageRunner
from apps.worker.stages.compose import run_compose_stage
from apps.worker.stages.stylized_parsing import parse_stylized_panels
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.panel_stylizer import StubPanelStylizer
from packages.adapters.publication_composer import StubPublicationComposer
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from packages.core.errors import PermanentStageError
from tests.unit.compose_fixtures import (
    JOB_ID,
    PANEL_BUCKET,
    PRJ_ID,
    STORY_BUCKET,
    WS_ID,
    assert_matches_publication_schema,
    seed_stage9_inputs,
    upload_json,
)


def _compose_message(plan_key: str, stylized_key: str, **extra: Any) -> StageMessage:
    return StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.COMPOSE,
        idempotency_key=f"{JOB_ID}:compose",
        payload={"page_plan_key": plan_key, "stylized_key": stylized_key, **extra},
    )


def test_run_compose_stage_uploads_valid_publication() -> None:
    storage = InMemoryStorageAdapter()
    plan_key, stylized_key = seed_stage9_inputs(storage)
    result = run_compose_stage(
        _compose_message(plan_key, stylized_key, page_format="us_comic"),
        storage=storage,
        composer=StubPublicationComposer(),
        story_bucket=STORY_BUCKET,
        panel_bucket=PANEL_BUCKET,
    )
    assert result.publication_id == f"pub_{JOB_ID}"
    assert result.page_format == "us_comic"
    assert (result.page_count, result.panel_count, result.bubble_count) == (1, 2, 3)

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "pub.json"
        storage.download_file(bucket=STORY_BUCKET, object_key=result.publication_key, dest_path=out)
        payload = json.loads(out.read_text(encoding="utf-8"))
    assert_matches_publication_schema(payload)


def test_run_compose_stage_rejects_bad_keys_and_format() -> None:
    storage = InMemoryStorageAdapter()
    plan_key, stylized_key = seed_stage9_inputs(storage)
    with pytest.raises(PermanentStageError, match="page_plan_key"):
        run_compose_stage(
            _compose_message("ws_other/p/page-plans/j/plan.json", stylized_key),
            storage=storage,
            composer=StubPublicationComposer(),
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )
    with pytest.raises(PermanentStageError, match="page_format"):
        run_compose_stage(
            _compose_message(plan_key, stylized_key, page_format="invalid_preset"),
            storage=storage,
            composer=StubPublicationComposer(),
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
        )


def test_parse_stylized_panels_rejects_unhashable_and_malformed() -> None:
    with pytest.raises(PermanentStageError):
        parse_stylized_panels(["not-a-dict"])
    with pytest.raises(PermanentStageError, match="schema_version"):
        parse_stylized_panels({"schema_version": "2.0", "panels": []})
    with pytest.raises(PermanentStageError, match="style_preset"):
        parse_stylized_panels(
            {
                "schema_version": "1.0",
                "job_id": JOB_ID,
                "workspace_id": WS_ID,
                "project_id": PRJ_ID,
                "page_plan_key": "k",
                "cache_key": "c",
                "stylizer_id": "s",
                "style_preset": ["unhashable"],
                "panels": [],
            }
        )


def _build_handoff_env() -> tuple[Any, StageRunner, TestClient, str]:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    plan_key, _ = seed_stage9_inputs(container.storage)
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-stage9",
            state=JobState.RUNNING,
            stages=[StageRun(StageName.PLAN_PAGES, JobState.SUCCEEDED, output_key=plan_key)],
        )
    )
    runner = StageRunner(
        jobs=container.jobs,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        stylizer=StubPanelStylizer(),
        publication_composer=StubPublicationComposer(),
    )
    return container, runner, TestClient(create_app(container)), plan_key


def test_stage8_hands_off_to_stage9_and_stage9_completes_job_and_api() -> None:
    container, runner, client, plan_key = _build_handoff_env()
    headers = {"X-Workspace-Id": WS_ID}
    assert client.get(f"/v1/jobs/{JOB_ID}/publication", headers=headers).status_code == 409

    runner.handle(
        StageMessage(
            JOB_ID, WS_ID, PRJ_ID, StageName.STYLIZE, f"{JOB_ID}:stylize",
            {"page_plan_key": plan_key},
        )
    )
    mid = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert mid is not None and mid.state == JobState.RUNNING
    queued = container.workflow.receive_messages(StageName.COMPOSE, max_messages=1)
    assert len(queued) == 1

    runner.handle(queued[0].message)
    done = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert done is not None and done.state == JobState.RUNNING
    assert len(container.workflow.receive_messages(StageName.EXPORT, max_messages=1)) == 1
    other = client.get(
        f"/v1/jobs/{JOB_ID}/publication", headers={"X-Workspace-Id": "ws_other"}
    )
    assert other.status_code == 404
    resp = client.get(f"/v1/jobs/{JOB_ID}/publication", headers=headers)
    assert resp.status_code == 200
    assert_matches_publication_schema(resp.json())


def test_terminal_stage_and_render_pool_routing() -> None:
    assert TERMINAL_STAGE == StageName.EXPORT
    assert stages_for_pool("render") == (StageName.COMPOSE, StageName.EXPORT)
    assert StageName.COMPOSE in stages_for_pool("all")
    assert StageName.COMPOSE not in stages_for_pool("media")
    assert StageName.COMPOSE not in stages_for_pool("ai")


def test_get_publication_500_for_foreign_missing_and_corrupt() -> None:
    container = build_container(Settings(env="test", auth_provider="dev_header"))
    assert isinstance(container.storage, InMemoryStorageAdapter)
    headers, client = {"X-Workspace-Id": WS_ID}, TestClient(create_app(container))
    corrupt_key = f"{WS_ID}/{PRJ_ID}/publications/job_corrupt/publication.1234567890ab.v1.json"
    upload_json(container.storage, corrupt_key, {"schema_version": "1.0", "bad": True})
    cases = (
        ("job_foreign", "ws_other/prj/publications/job_foreign/publication.v1.json"),
        (
            "job_missing",
            f"{WS_ID}/{PRJ_ID}/publications/job_missing/publication.1234567890ab.v1.json",
        ),
        ("job_corrupt", corrupt_key),
    )
    for jid, key in cases:
        container.jobs.create(
            Job(
                id=jid,
                workspace_id=WS_ID,
                project_id=PRJ_ID,
                idempotency_key=f"idem-{jid}",
                state=JobState.SUCCEEDED,
                stages=[StageRun(StageName.COMPOSE, JobState.SUCCEEDED, output_key=key)],
            )
        )
        assert client.get(f"/v1/jobs/{jid}/publication", headers=headers).status_code == 500
