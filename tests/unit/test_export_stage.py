"""Unit tests for Stage 10 worker stage, Stage 9->10 handoff, and export API endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.config import Settings
from apps.api.dependencies import Container, build_container
from apps.api.main import create_app
from apps.worker.runner import TERMINAL_STAGE, StageRunner
from apps.worker.stages.export import run_export_stage
from apps.worker.wiring import stages_for_pool
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.publication_composer import StubPublicationComposer
from packages.adapters.publication_exporter import StubPublicationExporter
from packages.core.domain import (
    Job,
    JobState,
    Project,
    StageMessage,
    StageName,
    StageRun,
)
from packages.core.errors import PermanentStageError
from tests.unit.compose_fixtures import (
    JOB_ID,
    PANEL_BUCKET,
    PRJ_ID,
    STORY_BUCKET,
    WS_ID,
    seed_stage9_inputs,
)
from tests.unit.export_fixtures import (
    assert_matches_export_schema,
    build_sample_publication,
    publication_json_bytes,
)

EXPORTS_BUCKET = "cxl-exports-dev"


def _seed_storage(storage: InMemoryStorageAdapter, tmp_path: Path) -> str:
    pub = build_sample_publication()
    pub_key = f"{WS_ID}/{PRJ_ID}/publications/{JOB_ID}/publication.seed123.v1.json"
    pub_file = tmp_path / "pub.json"
    pub_file.write_bytes(publication_json_bytes(pub))
    storage.upload_file(
        bucket=STORY_BUCKET,
        object_key=pub_key,
        src_path=pub_file,
        content_type="application/json",
    )
    for page in pub.pages:
        for panel in page.panels:
            jpg = tmp_path / f"{panel.panel_id}.jpg"
            jpg.write_bytes(b"\xff\xd8\xff\xe0test\xff\xd9")
            storage.upload_file(
                bucket=PANEL_BUCKET,
                object_key=panel.image_key,
                src_path=jpg,
                content_type="image/jpeg",
            )
    return pub_key


def _build_env(tmp_path: Path) -> tuple[Container, StageRunner, TestClient, str]:
    container = build_container(Settings())
    container.projects.create(
        Project(
            id=PRJ_ID,
            workspace_id=WS_ID,
            title="Export Test",
            rights_attested=True,
            rights_attestation_version="1.0",
        )
    )
    container.jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="idem-stage10",
            state=JobState.RUNNING,
        )
    )
    assert isinstance(container.storage, InMemoryStorageAdapter)
    pub_key = _seed_storage(container.storage, tmp_path)
    runner = StageRunner(
        jobs=container.jobs,
        projects=container.projects,
        workflow=container.workflow,
        storage=container.storage,
        media=FFmpegMediaAdapter(),
        publication_composer=StubPublicationComposer(),
        publication_exporter=StubPublicationExporter(),
    )
    return container, runner, TestClient(create_app(container)), pub_key


def test_run_export_stage_uploads_artifacts_and_valid_manifest(tmp_path: Path) -> None:
    storage = InMemoryStorageAdapter()
    pub_key = _seed_storage(storage, tmp_path)
    msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.EXPORT,
        f"{JOB_ID}:export",
        {"publication_key": pub_key, "formats": ["pdf", "png", "zip"], "target": "print"},
    )
    res = run_export_stage(
        msg,
        storage=storage,
        exporter=StubPublicationExporter(),
        story_bucket=STORY_BUCKET,
        panel_bucket=PANEL_BUCKET,
        exports_bucket=EXPORTS_BUCKET,
    )
    assert res.artifact_count == 3
    assert res.target == "print"
    assert res.total_bytes > 0

    manifest_file = tmp_path / "manifest.json"
    storage.download_file(bucket=STORY_BUCKET, object_key=res.export_key, dest_path=manifest_file)
    manifest: dict[str, Any] = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert_matches_export_schema(manifest)
    for art in manifest["artifacts"]:
        art_dest = tmp_path / f"dl.{art['format']}"
        storage.download_file(
            bucket=EXPORTS_BUCKET, object_key=art["object_key"], dest_path=art_dest
        )
        assert art_dest.stat().st_size == art["size_bytes"]


def test_run_export_stage_rejects_foreign_publication_key() -> None:
    storage = InMemoryStorageAdapter()
    msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.EXPORT,
        f"{JOB_ID}:export",
        {"publication_key": f"ws_other/{PRJ_ID}/publications/{JOB_ID}/pub.v1.json"},
    )
    with pytest.raises(PermanentStageError):
        run_export_stage(
            msg,
            storage=storage,
            exporter=StubPublicationExporter(),
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
            exports_bucket=EXPORTS_BUCKET,
        )


def test_stage9_hands_off_to_stage10_completes_job_and_serves_api(tmp_path: Path) -> None:
    container, runner, client, _ = _build_env(tmp_path)
    headers = {"X-Workspace-Id": WS_ID}
    assert client.get(f"/v1/jobs/{JOB_ID}/export", headers=headers).status_code == 409

    assert isinstance(container.storage, InMemoryStorageAdapter)
    plan_key, styl_key = seed_stage9_inputs(container.storage)
    runner.handle(
        StageMessage(
            JOB_ID,
            WS_ID,
            PRJ_ID,
            StageName.COMPOSE,
            f"{JOB_ID}:compose",
            {"page_plan_key": plan_key, "stylized_key": styl_key},
        )
    )
    mid = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert mid is not None and mid.state == JobState.RUNNING
    queued = container.workflow.receive_messages(StageName.EXPORT, max_messages=1)
    assert len(queued) == 1

    runner.handle(queued[0].message)
    done = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert done is not None and done.state == JobState.SUCCEEDED

    resp = client.get(f"/v1/jobs/{JOB_ID}/export", headers=headers)
    assert resp.status_code == 200
    assert_matches_export_schema(resp.json())


def test_post_publications_exports_enqueues_on_demand_export(tmp_path: Path) -> None:
    container, _, client, pub_key = _build_env(tmp_path)
    headers = {"X-Workspace-Id": WS_ID}
    resp_409 = client.post(
        f"/v1/publications/{JOB_ID}/exports",
        headers=headers,
        json={"formats": ["pdf"], "target": "print"},
    )
    assert resp_409.status_code == 409

    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.COMPOSE, status=JobState.SUCCEEDED, output_key=pub_key)
    )
    container.jobs.save(job)

    resp_202 = client.post(
        f"/v1/publications/{JOB_ID}/exports",
        headers=headers,
        json={"formats": ["pdf", "zip"], "target": "print"},
    )
    assert resp_202.status_code == 202
    body = resp_202.json()
    assert body["status"] == "queued"
    assert body["formats"] == ["pdf", "zip"]
    assert body["target"] == "print"
    queued = container.workflow.receive_messages(StageName.EXPORT, max_messages=1)
    assert len(queued) == 1
    assert queued[0].message.payload["publication_key"] == pub_key
    assert queued[0].message.payload["formats"] == ["pdf", "zip"]


def test_terminal_stage_and_render_pool_include_export() -> None:
    assert TERMINAL_STAGE == StageName.EXPORT
    assert stages_for_pool("render") == (StageName.COMPOSE, StageName.EXPORT)
    assert StageName.EXPORT in stages_for_pool("all")
