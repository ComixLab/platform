"""Export recovery (ADR-0020): healing limits, missing files, stale revival and DB failures."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from apps.api.config import Settings as ApiSettings
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.core.domain import (
    EXPORT_STALE_AFTER,
    EXPORT_STALE_ERROR,
    ExportRecord,
    ExportStatus,
    JobState,
    StageName,
    StageRun,
    utc_now,
)
from packages.core.errors import (
    FailureNotRecordedError,
    PersistenceError,
    PublicationExportError,
)
from tests.unit.compose_fixtures import JOB_ID, WS_ID
from tests.unit.test_export_on_demand import (
    HEADERS,
    _compose_done,
    _drain_export,
    _pipeline_export,
)
from tests.unit.test_export_records import LIST_URL, POST_URL
from tests.unit.test_export_stage import EXPORTS_BUCKET, _build_env


def _env(tmp_path: Path) -> tuple[Any, Any, Any, str]:
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    return container, runner, client, pub_key


def _post(client: Any, **body: Any) -> dict[str, Any]:
    return dict(client.post(POST_URL, headers=HEADERS, json=body).json())


def _job(container: Any) -> Any:
    return container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)


def _records(container: Any) -> list[ExportRecord]:
    return list(container.exports.list_for_job(workspace_id=WS_ID, job_id=JOB_ID))


def _fail_pipeline_once(
    runner: Any, monkeypatch: pytest.MonkeyPatch, pub_key: str, *, final: bool
) -> None:
    exporter = runner._handlers._publication_exporter
    with monkeypatch.context() as patch:
        patch.setattr(exporter, "export", MagicMock(side_effect=PublicationExportError("crash")))
        with pytest.raises(PublicationExportError):
            runner.handle(_pipeline_export(pub_key), final_attempt=final)


def test_no_healing_while_the_pipeline_will_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, pub_key = _env(tmp_path)
    _fail_pipeline_once(runner, monkeypatch, pub_key, final=False)
    _post(client, target="print")
    _drain_export(container, runner)
    assert _job(container).state == JobState.RUNNING

    runner.handle(_pipeline_export(pub_key))
    assert _job(container).state == JobState.SUCCEEDED
    assert all(r.status == ExportStatus.SUCCEEDED for r in _records(container))


def test_only_a_pipeline_equivalent_export_heals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, pub_key = _env(tmp_path)
    _fail_pipeline_once(runner, monkeypatch, pub_key, final=True)
    _post(client, target="print")
    _post(client, formats=["pdf"])
    _drain_export(container, runner)
    assert _job(container).state == JobState.FAILED


def test_skipped_stage_delivery_settles_its_record(tmp_path: Path) -> None:
    container, runner, _, pub_key = _env(tmp_path)
    runner.handle(_pipeline_export(pub_key))
    [done] = _records(container)
    stuck = ExportRecord(
        export_id="exp_00000000000b",
        workspace_id=done.workspace_id,
        project_id=done.project_id,
        job_id=done.job_id,
        publication_key=done.publication_key,
        target=done.target,
        formats=done.formats,
        status=ExportStatus.RUNNING,
    )
    container.exports._records[(WS_ID, stuck.export_id)] = stuck  # a second, orphaned record
    runner.handle(_pipeline_export(pub_key))
    settled = container.exports.get(workspace_id=WS_ID, job_id=JOB_ID, export_id=stuck.export_id)
    assert settled.status == ExportStatus.FAILED and settled.error_code == "ExportSuperseded"


@pytest.mark.parametrize("lost", ["manifest", "file"])
def test_export_with_missing_files_is_rendered_again(tmp_path: Path, lost: str) -> None:
    container, runner, client, _ = _env(tmp_path)
    first = _post(client)
    _drain_export(container, runner)
    storage = container.storage
    assert isinstance(storage, InMemoryStorageAdapter)
    [record] = _records(container)
    doomed = (
        (container.settings.media_story_bucket, record.export_key)
        if lost == "manifest"
        else (EXPORTS_BUCKET, next(k for b, k in storage._objects if b == EXPORTS_BUCKET))
    )
    del storage._objects[doomed]

    again = _post(client)
    assert again["export_id"] != first["export_id"] and again["status"] == "queued"
    retired = client.get(f"{LIST_URL}/{first['export_id']}", headers=HEADERS).json()
    assert retired["status"] == "failed" and retired["error_code"] == "ExportMissing"


def test_pipeline_renders_again_when_the_reused_files_are_gone(tmp_path: Path) -> None:
    container, runner, client, pub_key = _env(tmp_path)
    first = _post(client)
    _drain_export(container, runner)
    for key in [k for k in container.storage._objects if k[0] == EXPORTS_BUCKET]:
        del container.storage._objects[key]
    runner.handle(_pipeline_export(pub_key))
    export = client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).json()
    assert export["export_id"] != first["export_id"]


def test_backend_change_is_not_served_old_output(tmp_path: Path) -> None:
    container, runner, client, _ = _env(tmp_path)
    first = _post(client)
    _drain_export(container, runner)
    container.settings = ApiSettings(exporter_backend="playwright")
    assert _post(client)["export_id"] != first["export_id"]


def _expire(container: Any) -> str:
    [record] = _records(container)
    old = utc_now() - EXPORT_STALE_AFTER - timedelta(minutes=1)
    container.exports._records[(WS_ID, record.export_id)].updated_at = old
    return record.export_id


def test_worker_revives_an_export_that_only_waited_too_long(tmp_path: Path) -> None:
    container, runner, client, _ = _env(tmp_path)
    _post(client)
    export_id = _expire(container)
    seen = client.get(f"{LIST_URL}/{export_id}", headers=HEADERS).json()
    assert seen["error_code"] == EXPORT_STALE_ERROR
    _drain_export(container, runner)
    revived = client.get(f"{LIST_URL}/{export_id}", headers=HEADERS).json()
    assert revived["status"] == "succeeded" and revived["error_code"] is None


def test_success_overrides_an_expiry_that_happened_mid_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, _ = _env(tmp_path)
    export_id = _post(client)["export_id"]
    exporter = runner._handlers._publication_exporter
    render = exporter.export

    def _slow(request: Any) -> Any:
        _expire(container)
        client.get(LIST_URL, headers=HEADERS)
        return render(request)

    monkeypatch.setattr(exporter, "export", _slow)
    _drain_export(container, runner)
    done = client.get(f"{LIST_URL}/{export_id}", headers=HEADERS).json()
    assert done["status"] == "succeeded"


def test_no_revival_once_a_newer_export_replaced_it(tmp_path: Path) -> None:
    container, runner, client, _ = _env(tmp_path)
    old_id = _post(client)["export_id"]
    _expire(container)
    new_id = _post(client)["export_id"]
    _drain_export(container, runner)
    by_id = {r.export_id: r.status for r in _records(container)}
    assert by_id == {old_id: ExportStatus.FAILED, new_id: ExportStatus.SUCCEEDED}


@pytest.mark.parametrize("fail_on", [ExportStatus.RUNNING, ExportStatus.SUCCEEDED])
def test_unrecorded_state_keeps_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_on: ExportStatus
) -> None:
    container, runner, client, _ = _env(tmp_path)
    _post(client)
    [queued] = container.workflow.receive_messages(StageName.EXPORT)
    save = container.exports.save

    def _flaky(record: ExportRecord) -> bool:
        if record.status == fail_on:
            raise PersistenceError("db down")
        return bool(save(record))

    monkeypatch.setattr(container.exports, "save", _flaky)
    with pytest.raises(FailureNotRecordedError):
        runner.handle(queued.message, final_attempt=True)


def test_reusing_a_finished_export_heals_a_failed_job(tmp_path: Path) -> None:
    container, runner, client, _ = _env(tmp_path)
    first = _post(client)
    _drain_export(container, runner)
    job = _job(container)
    job.stages.append(StageRun(stage=StageName.EXPORT, status=JobState.FAILED, error_code="Boom"))
    job.state = JobState.FAILED
    container.jobs.save(job)
    assert _post(client)["export_id"] == first["export_id"]
    assert _job(container).state == JobState.SUCCEEDED
    assert client.get(f"/v1/jobs/{JOB_ID}/export", headers=HEADERS).status_code == 200
