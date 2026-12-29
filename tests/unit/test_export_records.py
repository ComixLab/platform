"""Export records (ADR-0020): status, deduplication, listing, healing and both repositories."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import sessionmaker

from packages.adapters.in_memory_exports import InMemoryExportRepository
from packages.adapters.postgres import Base, PostgresExportRepository, create_db_engine
from packages.core.domain import (
    EXPORT_STALE_AFTER,
    ExportRecord,
    ExportStatus,
    JobState,
    StageName,
    export_fingerprint,
    utc_now,
)
from packages.core.errors import PermanentStageError, PublicationExportConfigError
from packages.core.ports import ExportRepositoryPort
from tests.unit.compose_fixtures import JOB_ID, PRJ_ID, WS_ID
from tests.unit.test_export_on_demand import (
    HEADERS,
    _compose_done,
    _drain_export,
    _pipeline_export,
)
from tests.unit.test_export_stage import _build_env

POST_URL = f"/v1/publications/{JOB_ID}/exports"
LIST_URL = f"/v1/jobs/{JOB_ID}/exports"


def _record(export_id: str = "exp_000000000001", **changes: Any) -> ExportRecord:
    base = ExportRecord(
        export_id=export_id,
        workspace_id="ws_alpha",
        project_id="prj_1",
        job_id="job_1",
        publication_key="ws_alpha/prj_1/publications/job_1/publication.a.v1.json",
        target="screen",
        formats=("zip", "pdf"),
    )
    return dataclasses.replace(base, **changes)


def _sqlite_repo(tmp_path: Path) -> PostgresExportRepository:
    # create_all rather than Alembic: its logging setup would silence loggers for later tests.
    engine = create_db_engine(f"sqlite+pysqlite:///{tmp_path / 'exports.db'}")
    Base.metadata.create_all(engine)
    return PostgresExportRepository(sessionmaker(bind=engine))


@pytest.fixture(params=["memory", "sql"])
def repo(request: pytest.FixtureRequest, tmp_path: Path) -> ExportRepositoryPort:
    if request.param == "memory":
        return InMemoryExportRepository()
    return _sqlite_repo(tmp_path)


def test_fingerprint_ignores_format_order_only() -> None:
    base = export_fingerprint("k", "screen", ["zip", "pdf"], "stub")
    assert base == export_fingerprint("k", "screen", ["pdf", "zip", "pdf"], "stub")
    assert base != export_fingerprint("k", "print", ["pdf", "zip"], "stub")
    assert base != export_fingerprint("j", "screen", ["pdf", "zip"], "stub")
    assert base != export_fingerprint("k", "screen", ["pdf", "zip"], "playwright")


def test_repository_contract_claim_save_and_tenancy(repo: ExportRepositoryPort) -> None:
    first = _record()
    assert repo.claim(first).export_id == first.export_id
    assert repo.claim(_record("exp_000000000002")).export_id == first.export_id

    scope = {"job_id": "job_1", "export_id": first.export_id}
    assert repo.get(workspace_id="ws_other", **scope) is None
    assert repo.list_for_job(workspace_id="ws_other", job_id="job_1") == []

    repo.save(first.transition(ExportStatus.FAILED, error_code="Boom"))
    repo.save(first.transition(ExportStatus.RUNNING))  # settled records never change
    stored = repo.get(workspace_id="ws_alpha", **scope)
    assert stored is not None and stored.status == ExportStatus.FAILED
    assert stored.error_code == "Boom" and stored.formats == ("pdf", "zip")

    later = _record("exp_000000000003", created_at=utc_now() + timedelta(seconds=1))
    assert repo.claim(later).export_id == later.export_id  # a failed export is not reused
    listed = repo.list_for_job(workspace_id="ws_alpha", job_id="job_1")
    assert [r.export_id for r in listed] == [later.export_id, first.export_id]
    [newest] = repo.list_for_job(workspace_id="ws_alpha", job_id="job_1", limit=1)
    assert newest.export_id == later.export_id


def test_post_reuses_queued_and_succeeded_exports(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    first = client.post(POST_URL, headers=HEADERS, json={}).json()
    again = client.post(POST_URL, headers=HEADERS, json={"formats": ["zip", "png", "pdf"]}).json()
    assert again["export_id"] == first["export_id"] and again["status"] == "queued"
    assert len(container.workflow.enqueued) == 1  # type: ignore[attr-defined]

    _drain_export(container, runner)
    done = client.post(POST_URL, headers=HEADERS, json={}).json()
    assert done["export_id"] == first["export_id"] and done["status"] == "succeeded"
    other = client.post(POST_URL, headers=HEADERS, json={"target": "print"}).json()
    assert other["export_id"] != first["export_id"]


def test_pipeline_export_is_listed_and_reused(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    runner.handle(_pipeline_export(pub_key))
    [listed] = client.get(LIST_URL, headers=HEADERS).json()["exports"]
    assert listed["status"] == "succeeded"
    reused = client.post(POST_URL, headers=HEADERS, json={}).json()
    assert reused["export_id"] == listed["export_id"]
    assert container.workflow.enqueued == []  # type: ignore[attr-defined]
    other = {"X-Workspace-Id": "ws_other0000000"}
    assert client.get(LIST_URL, headers=other).status_code == 404


def test_export_made_before_records_is_still_listed_and_readable(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    runner.handle(_pipeline_export(pub_key))
    container.exports = InMemoryExportRepository()  # as if rendered before this change
    [listed] = client.get(LIST_URL, headers=HEADERS).json()["exports"]
    one = client.get(f"{LIST_URL}/{listed['export_id']}", headers=HEADERS).json()
    assert one["status"] == "succeeded" and one["manifest"]["export_id"] == listed["export_id"]
    assert client.get(f"{LIST_URL}/exp_000000000009", headers=HEADERS).status_code == 404


def _break_exporter(runner: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    exporter = runner._handlers._publication_exporter
    error = PublicationExportConfigError("broken")
    monkeypatch.setattr(exporter, "export", MagicMock(side_effect=error))


def test_failed_on_demand_export_is_visible_and_spares_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    runner.handle(_pipeline_export(pub_key))
    export_id = client.post(POST_URL, headers=HEADERS, json={"target": "print"}).json()["export_id"]
    _break_exporter(runner, monkeypatch)
    with pytest.raises(PermanentStageError):
        _drain_export(container, runner)

    status = client.get(f"{LIST_URL}/{export_id}", headers=HEADERS).json()
    assert status["status"] == "failed" and status["error_code"] == "PermanentStageError"
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.SUCCEEDED
    retry = client.post(POST_URL, headers=HEADERS, json={"target": "print"}).json()
    assert retry["export_id"] != export_id


def test_on_demand_success_heals_failed_pipeline_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    unrelated = client.post(POST_URL, headers=HEADERS, json={"target": "print"}).json()
    [queued_print] = container.workflow.receive_messages(StageName.EXPORT)  # type: ignore[attr-defined]
    with monkeypatch.context() as patch:
        _break_exporter(runner, patch)
        with pytest.raises(PermanentStageError):
            runner.handle(_pipeline_export(pub_key))
    failed, other = client.get(LIST_URL, headers=HEADERS).json()["exports"]
    assert failed["status"] == "failed"
    assert other["export_id"] == unrelated["export_id"] and other["status"] == "queued"
    assert queued_print.message.payload["target"] == "print"
    assert client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).status_code == 409

    export_id = client.post(POST_URL, headers=HEADERS, json={}).json()["export_id"]
    _drain_export(container, runner)

    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.SUCCEEDED
    stage = next(s for s in job.stages if s.stage == StageName.EXPORT)
    assert stage.status == JobState.SUCCEEDED and stage.error_code is None
    healed = client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS)
    assert healed.json()["export_id"] == export_id


def test_exhausted_retries_and_stale_exports_become_failed(tmp_path: Path) -> None:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    export_id = client.post(POST_URL, headers=HEADERS, json={}).json()["export_id"]
    [queued] = container.workflow.receive_messages(StageName.EXPORT)  # type: ignore[attr-defined]
    runner.fail_job(queued.message, error_code="MaxDequeueExceeded")
    status = client.get(f"{LIST_URL}/{export_id}", headers=HEADERS).json()
    assert status["error_code"] == "MaxDequeueExceeded"

    old = utc_now() - EXPORT_STALE_AFTER - timedelta(minutes=1)
    lost = _record(
        "exp_00000000000a",
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        job_id=JOB_ID,
        publication_key=pub_key,
        formats=("pdf",),
        updated_at=old,
    )
    container.exports.claim(lost)
    fresh = client.post(POST_URL, headers=HEADERS, json={"formats": ["pdf"]}).json()
    assert fresh["export_id"] != lost.export_id and fresh["status"] == "queued"
    expired = client.get(f"{LIST_URL}/{lost.export_id}", headers=HEADERS).json()
    assert expired["error_code"] == "ExportStale"


def test_enqueue_failure_leaves_a_failed_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, _, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    broken = MagicMock(side_effect=RuntimeError("queue down"))
    monkeypatch.setattr(container.workflow, "enqueue_stage", broken)
    assert client.post(POST_URL, headers=HEADERS, json={}).status_code == 503
    [listed] = client.get(LIST_URL, headers=HEADERS).json()["exports"]
    assert listed["status"] == "failed" and listed["error_code"] == "EnqueueFailed"
