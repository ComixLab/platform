"""Queue backlog, wait-time, delivery-outcome and job-outcome metrics."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from apps.worker.drain import drain_media_queues
from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.observability import (
    instruments,
    record_job_outcome,
    record_queue_depth,
    record_queue_event,
    record_queue_wait,
)
from packages.adapters.panel_stylizer import StubPanelStylizer
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemoryMetricReader]:
    """Route cached instruments to a private in-memory provider for the test."""
    memory = InMemoryMetricReader()
    meter = MeterProvider(metric_readers=[memory]).get_meter("test")
    monkeypatch.setattr(instruments, "_meter", lambda: meter)
    for factory in (instruments.counter, instruments.histogram, instruments.gauge):
        factory.cache_clear()
    yield memory
    for factory in (instruments.counter, instruments.histogram, instruments.gauge):
        factory.cache_clear()


def _points(reader: InMemoryMetricReader) -> dict[str, list[Any]]:
    data = reader.get_metrics_data()
    found: dict[str, list[Any]] = {}
    for resource in data.resource_metrics if data else []:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                found.setdefault(metric.name, []).extend(metric.data.data_points)
    return found


def test_queue_metrics_record_depth_wait_events_and_job_outcomes(
    reader: InMemoryMetricReader,
) -> None:
    record_queue_depth(queue="comixlab.ai.plan-pages", depth=7)
    record_queue_wait(stage="comixlab.ai.plan-pages", wait_ms=1500.0)
    record_queue_wait(stage="comixlab.ai.plan-pages", wait_ms=-5.0)
    record_queue_event(stage="comixlab.ai.plan-pages", event="retry_scheduled")
    record_job_outcome(state="failed", final_stage="comixlab.ai.plan-pages")
    points = _points(reader)
    assert points["comixlab.queue.depth"][0].value == 7
    assert points["comixlab.queue.depth"][0].attributes == {"queue": "comixlab.ai.plan-pages"}
    wait = points["comixlab.queue.wait_ms"][0]
    assert wait.count == 2 and wait.min == 0.0 and wait.max == 1500.0
    assert points["comixlab.queue.events"][0].attributes["event"] == "retry_scheduled"
    assert points["comixlab.job.outcomes"][0].attributes["state"] == "failed"


def test_instruments_are_created_once_and_reused(reader: InMemoryMetricReader) -> None:
    first = instruments.counter("comixlab.test.counter", "test")
    assert first is instruments.counter("comixlab.test.counter", "test")


def test_drain_reports_backlog_wait_and_delivery_outcomes(reader: InMemoryMetricReader) -> None:
    jobs = InMemoryJobRepository()
    workflow = InMemoryWorkflowAdapter()
    jobs.create(
        Job(
            id="job_q",
            workspace_id="ws_1",
            project_id="prj_1",
            idempotency_key="idem-q",
            state=JobState.QUEUED,
            stages=[StageRun(StageName.STYLIZE)],
        )
    )
    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=InMemoryStorageAdapter(),
        media=FFmpegMediaAdapter(),
        stylizer=StubPanelStylizer(),
    )
    # No page_plan_key in the payload: a permanent failure the worker must count and ack.
    workflow.enqueue_stage(
        StageMessage("job_q", "ws_1", "prj_1", StageName.STYLIZE, "job_q:stylize", {})
    )

    processed = drain_media_queues(
        runner=runner, consumer=workflow, stages=(StageName.STYLIZE,), max_messages=5
    )

    points = _points(reader)
    assert processed == 1
    assert points["comixlab.queue.depth"][-1].value == 0  # drained: the final gauge reads empty
    assert points["comixlab.queue.wait_ms"][0].count == 1
    events = {p.attributes["event"] for p in points["comixlab.queue.events"]}
    assert events == {"permanent_failure"}
    assert points["comixlab.job.outcomes"][0].attributes["state"] == "failed"
