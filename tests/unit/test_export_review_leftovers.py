"""Export records stay truthful when a state read or write is lost, or two requests race."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from packages.core.domain import (
    EXPORT_STALE_AFTER,
    EXPORT_STALE_ERROR,
    ExportRecord,
    ExportStatus,
    JobState,
    StageName,
    utc_now,
)
from packages.core.errors import FailureNotRecordedError, PersistenceError
from tests.unit.compose_fixtures import WS_ID
from tests.unit.test_export_on_demand import _pipeline_export
from tests.unit.test_export_recovery import _env, _job, _post, _records
from tests.unit.test_export_stage import EXPORTS_BUCKET


def _fail_saving(container: Any, patch: pytest.MonkeyPatch, status: ExportStatus) -> None:
    save = container.exports.save

    def _flaky(record: ExportRecord) -> bool:
        if record.status == status:
            raise PersistenceError("db down")
        return bool(save(record))

    patch.setattr(container.exports, "save", _flaky)


def _queued_export(container: Any) -> Any:
    [queued] = container.workflow.receive_messages(StageName.EXPORT)
    return queued.message


@pytest.mark.parametrize("read", ["list_for_job", "get"])
def test_unreadable_records_keep_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read: str
) -> None:
    container, runner, client, pub_key = _env(tmp_path)
    _post(client)
    message = _queued_export(container) if read == "get" else _pipeline_export(pub_key)
    broken = MagicMock(side_effect=PersistenceError("db down"))
    monkeypatch.setattr(container.exports, read, broken)

    with pytest.raises(FailureNotRecordedError):
        runner.fail_job(message, error_code="MaxDequeueExceeded")


@pytest.mark.parametrize("rendered", [True, False])
def test_exhausted_on_demand_export_is_judged_by_its_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rendered: bool
) -> None:
    container, runner, client, _ = _env(tmp_path)
    _post(client)
    message = _queued_export(container)
    with monkeypatch.context() as patch:
        _fail_saving(container, patch, ExportStatus.SUCCEEDED)
        with pytest.raises(FailureNotRecordedError):
            runner.handle(message)
    if not rendered:
        for key in [k for k in container.storage._objects if k[0] == EXPORTS_BUCKET]:
            del container.storage._objects[key]

    runner.fail_job(message, error_code="MaxDequeueExceeded")

    [record] = _records(container)
    expected = ExportStatus.SUCCEEDED if rendered else ExportStatus.FAILED
    assert record.status == expected
    assert (record.export_key is not None) == rendered


def test_lost_success_of_a_pipeline_render_is_not_recorded_as_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    container, runner, client, pub_key = _env(tmp_path)
    save = container.exports.save
    lost = [PersistenceError("db blip")]

    def _blip(record: ExportRecord) -> bool:
        if record.status == ExportStatus.SUCCEEDED and lost:
            raise lost.pop()
        return bool(save(record))

    monkeypatch.setattr(container.exports, "save", _blip)
    with pytest.raises(PersistenceError):
        runner.handle(_pipeline_export(pub_key), final_attempt=True)

    [record] = _records(container)
    assert record.status == ExportStatus.SUCCEEDED
    assert _post(client)["export_id"] == record.export_id  # reused, which also heals the job
    assert _job(container).state == JobState.SUCCEEDED


@pytest.mark.parametrize("unusable", ["stale", "files_gone"])
def test_losing_the_race_to_retire_an_export_claims_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unusable: str
) -> None:
    container, runner, client, _ = _env(tmp_path)
    first = _post(client)
    if unusable == "stale":
        [record] = _records(container)
        old = utc_now() - EXPORT_STALE_AFTER - timedelta(minutes=1)
        container.exports._records[(WS_ID, record.export_id)].updated_at = old
    else:
        runner.handle(_queued_export(container))
        for key in [k for k in container.storage._objects if k[0] == EXPORTS_BUCKET]:
            del container.storage._objects[key]
    save = container.exports.save

    def _beaten(record: ExportRecord) -> bool:
        save(record)  # the concurrent request retires it first
        return False

    monkeypatch.setattr(container.exports, "save", _beaten)
    again = _post(client)

    assert again["export_id"] != first["export_id"] and again["status"] == "queued"
    old_record = next(r for r in _records(container) if r.export_id == first["export_id"])
    assert old_record.status == ExportStatus.FAILED
    if unusable == "stale":
        assert old_record.error_code == EXPORT_STALE_ERROR
