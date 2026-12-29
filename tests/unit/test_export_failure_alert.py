"""On-demand export failures are counted once, so the Grafana rule can alert on them."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from apps.worker.drain import drain_media_queues
from packages.core.domain import JobState, StageName
from packages.core.errors import (
    FailureNotRecordedError,
    PublicationExportConfigError,
    PublicationExportError,
)
from tests.unit.compose_fixtures import JOB_ID, WS_ID
from tests.unit.test_export_on_demand import _compose_done, _pipeline_export
from tests.unit.test_export_records import POST_URL
from tests.unit.test_export_stage import _build_env
from tests.unit.test_queue_observability import _points, reader

__all__ = ["reader"]

RULES_PATH = Path("docs/observability/comixlab-alert-rules.yaml")
MAX_DEQUEUE = 3


def _requested_export(tmp_path: Path) -> tuple[Any, Any, Any]:
    """Queue one on-demand export and return it with its container and runner."""
    container, runner, client, pub_key = _build_env(tmp_path)
    _compose_done(container, pub_key)
    assert client.post(POST_URL, headers={"X-Workspace-Id": WS_ID}, json={}).status_code == 202
    (queued,) = container.workflow.receive_messages(StageName.EXPORT, max_messages=10)
    return container, runner, queued.message


def _break_exporter(runner: Any, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    exporter = runner._handlers._publication_exporter
    monkeypatch.setattr(exporter, "export", MagicMock(side_effect=error))


def _drain(container: Any, runner: Any) -> None:
    drain_media_queues(
        runner=runner,
        consumer=container.workflow,
        stages=(StageName.EXPORT,),
        max_messages=1,
        max_dequeue_count=MAX_DEQUEUE,
        retry_delay_seconds=0,
    )


def _failures(reader: InMemoryMetricReader) -> dict[str, int]:
    points = _points(reader).get("comixlab.export.failures", [])
    return {p.attributes["error_code"]: p.value for p in points}


def test_permanent_failure_is_counted_once_even_when_redelivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: InMemoryMetricReader
) -> None:
    container, runner, message = _requested_export(tmp_path)
    _break_exporter(runner, monkeypatch, PublicationExportConfigError("bad request"))

    container.workflow.enqueue_stage(message)
    _drain(container, runner)
    container.workflow.enqueue_stage(message)  # ack lost: the settled record is skipped
    _drain(container, runner)
    runner.fail_job(message, error_code="MaxDequeueExceeded")

    assert _failures(reader) == {"PermanentStageError": 1}


def test_transient_failure_is_counted_only_on_the_final_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: InMemoryMetricReader
) -> None:
    _, runner, message = _requested_export(tmp_path)
    _break_exporter(runner, monkeypatch, PublicationExportError("chromium crashed"))

    with pytest.raises(PublicationExportError):
        runner.handle(message, final_attempt=False)
    assert _failures(reader) == {}
    with pytest.raises(PublicationExportError):
        runner.handle(message, final_attempt=True)

    assert _failures(reader) == {"PublicationExportError": 1}


def test_export_whose_worker_kept_dying_is_counted(
    tmp_path: Path, reader: InMemoryMetricReader
) -> None:
    _, runner, message = _requested_export(tmp_path)

    runner.fail_job(message, error_code="MaxDequeueExceeded")
    runner.fail_job(message, error_code="MaxDequeueExceeded")

    assert _failures(reader) == {"MaxDequeueExceeded": 1}


def test_unrecorded_failure_is_counted_when_it_is_finally_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: InMemoryMetricReader
) -> None:
    container, runner, message = _requested_export(tmp_path)
    with monkeypatch.context() as broken:
        broken.setattr(container.exports, "save", MagicMock(side_effect=RuntimeError("db down")))
        with pytest.raises(FailureNotRecordedError):
            runner.fail_job(message, error_code="MaxDequeueExceeded")
    assert _failures(reader) == {}

    runner.fail_job(message, error_code="MaxDequeueExceeded")

    assert _failures(reader) == {"MaxDequeueExceeded": 1}


def test_cancelled_job_and_pipeline_failures_are_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: InMemoryMetricReader
) -> None:
    container, runner, message = _requested_export(tmp_path)
    job = container.jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    pub_key = job.stages[-1].output_key
    job.state = JobState.CANCELLED
    container.jobs.save(job)
    runner.handle(message)

    job.state = JobState.RUNNING
    container.jobs.save(job)
    _break_exporter(runner, monkeypatch, PublicationExportError("chromium crashed"))
    with pytest.raises(PublicationExportError):
        runner.handle(_pipeline_export(pub_key), final_attempt=True)

    assert _failures(reader) == {}


def test_alert_rule_fires_on_the_recorded_metric() -> None:
    rule = RULES_PATH.read_text(encoding="utf-8").split("- alert: ComixLabExportFailed")[1]
    selector = re.search(r'__name__=~"([^"]+)"', rule)
    assert selector is not None
    for name in ("comixlab_export_failures", "comixlab_export_failures_total"):
        assert re.fullmatch(selector.group(1), name)
    for clause in ("sum by (error_code)", "[10m])) > 0", "for: 0m"):
        assert clause in rule.split("- alert:")[0]
