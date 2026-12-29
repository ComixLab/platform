"""On-demand Stage 10 exports: own export record, presigned downloads, error mapping."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from apps.worker.stages.export import run_export_stage
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.core.domain import JobState, StageMessage, StageName, StageRun
from packages.core.errors import (
    PermanentStageError,
    PublicationExportConfigError,
    PublicationExportError,
)
from tests.unit.compose_fixtures import JOB_ID, PANEL_BUCKET, PRJ_ID, STORY_BUCKET, WS_ID
from tests.unit.test_export_stage import EXPORTS_BUCKET, _build_env

HEADERS = {"X-Workspace-Id": WS_ID}


def _compose_done(container: object, pub_key: str) -> None:
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)  # type: ignore[attr-defined]
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.COMPOSE, status=JobState.SUCCEEDED, output_key=pub_key)
    )
    container.jobs.save(job)  # type: ignore[attr-defined]


def _pipeline_export(pub_key: str) -> StageMessage:
    return StageMessage(
        JOB_ID, WS_ID, PRJ_ID, StageName.EXPORT, f"{JOB_ID}:export", {"publication_key": pub_key}
    )


def _drain_export(container: object, runner: object) -> None:
    for queued in container.workflow.receive_messages(StageName.EXPORT, max_messages=10):  # type: ignore[attr-defined]
        runner.handle(queued.message)  # type: ignore[attr-defined]


def test_on_demand_export_runs_after_pipeline_export_without_touching_job(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    runner.handle(_pipeline_export(pub_key))
    pipeline = client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).json()

    resp = client.post(
        f"/v1/publications/{JOB_ID}/exports",
        headers=HEADERS,
        json={"formats": ["pdf"], "target": "print"},
    )
    assert resp.status_code == 202
    export_id = resp.json()["export_id"]
    pending = client.get(f"/v1/jobs/{JOB_ID}/exports/{export_id}", headers=HEADERS)
    assert pending.status_code == 200
    assert pending.json()["status"] == "queued" and pending.json()["manifest"] is None
    files = f"/v1/jobs/{JOB_ID}/exports/{export_id}/files/pdf"
    assert client.get(files, headers=HEADERS).status_code == 409

    _drain_export(container, runner)

    done = client.get(f"/v1/jobs/{JOB_ID}/exports/{export_id}", headers=HEADERS)
    assert done.status_code == 200
    assert done.json()["status"] == "succeeded"
    body = done.json()["manifest"]
    assert body["target"] == "print"
    assert [a["format"] for a in body["artifacts"]] == ["pdf"]
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.SUCCEEDED
    assert client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).json() == pipeline


def test_on_demand_before_pipeline_export_does_not_starve_pipeline(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    resp = client.post(
        f"/v1/publications/{JOB_ID}/exports", headers=HEADERS, json={"formats": ["pdf"]}
    )
    assert resp.status_code == 202
    _drain_export(container, runner)
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.RUNNING  # pipeline export still to run

    runner.handle(_pipeline_export(pub_key))
    export = client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).json()
    assert sorted(a["format"] for a in export["artifacts"]) == ["pdf", "png", "zip"]


def test_download_route_presigns_known_format_only(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    export_id = client.post(
        f"/v1/publications/{JOB_ID}/exports", headers=HEADERS, json={"formats": ["pdf"]}
    ).json()["export_id"]
    _drain_export(container, runner)
    base = f"/v1/jobs/{JOB_ID}/exports/{export_id}/files"

    ok = client.get(f"{base}/pdf", headers=HEADERS)
    assert ok.status_code == 200
    body = ok.json()
    assert body["url"].startswith(f"memory://{EXPORTS_BUCKET}/{WS_ID}/{PRJ_ID}/exports/{JOB_ID}/")
    assert body["content_type"] == "application/pdf"
    assert body["filename"] == f"comic-{export_id}.pdf"
    assert client.get(f"{base}/png", headers=HEADERS).status_code == 404
    assert client.get(f"{base}/exe", headers=HEADERS).status_code == 422


def test_export_routes_reject_bad_ids_and_other_workspaces(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    export_id = client.post(
        f"/v1/publications/{JOB_ID}/exports", headers=HEADERS, json={}
    ).json()["export_id"]
    _drain_export(container, runner)

    assert client.get(f"/v1/jobs/{JOB_ID}/exports/..%2Fx", headers=HEADERS).status_code == 404
    bad = client.get(f"/v1/jobs/{JOB_ID}/exports/exp_zzzzzzzzzzzz", headers=HEADERS)
    assert bad.status_code == 404
    other = {"X-Workspace-Id": "ws_other0000000"}
    assert client.get(f"/v1/jobs/{JOB_ID}/exports/{export_id}", headers=other).status_code == 404


def test_post_export_validates_state_and_reports_enqueue_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, _, client, pub_key = _build_env(tmp_path)
    url = f"/v1/publications/{JOB_ID}/exports"
    assert client.post(url, headers=HEADERS, json={}).status_code == 409  # not composed

    _compose_done(container, pub_key)
    monkeypatch.setattr(
        container.workflow, "enqueue_stage", MagicMock(side_effect=RuntimeError("queue down"))
    )
    assert client.post(url, headers=HEADERS, json={}).status_code == 503

    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.state = JobState.CANCELLED
    container.jobs.save(job)
    assert client.post(url, headers=HEADERS, json={}).status_code == 409


def test_lost_on_demand_export_never_fails_the_job(tmp_path: Path) -> None:
    container, runner, _, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    runner.handle(_pipeline_export(pub_key))
    msg = StageMessage(
        JOB_ID,
        WS_ID,
        PRJ_ID,
        StageName.EXPORT,
        f"{JOB_ID}:export:exp_000000000001",
        {"publication_key": pub_key, "export_id": "exp_000000000001"},
    )
    runner.fail_job(msg, error_code="MaxDequeueExceeded")
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.SUCCEEDED


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (PublicationExportConfigError("bad request"), PermanentStageError),
        (PublicationExportError("chromium crashed"), PublicationExportError),
    ],
)
def test_only_deterministic_export_errors_are_permanent(
    tmp_path: Path, error: PublicationExportError, expected: type[Exception]
) -> None:
    container, _, _, pub_key = _build_env(tmp_path)
    assert isinstance(container.storage, InMemoryStorageAdapter)
    exporter = MagicMock()
    exporter.exporter_id = "test"
    exporter.export.side_effect = error
    with pytest.raises(expected) as info:
        run_export_stage(
            _pipeline_export(pub_key),
            storage=container.storage,
            exporter=exporter,
            story_bucket=STORY_BUCKET,
            panel_bucket=PANEL_BUCKET,
            exports_bucket=EXPORTS_BUCKET,
        )
    assert type(info.value) is expected
