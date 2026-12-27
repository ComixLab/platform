"""A worker killed between publishing the next stage and saving success must recover cleanly."""

from __future__ import annotations

import pytest

from apps.worker.runner import StageRunner
from packages.adapters.in_memory import (
    InMemoryJobRepository,
    InMemoryStorageAdapter,
    InMemoryWorkflowAdapter,
)
from packages.adapters.media.ffmpeg import FFmpegMediaAdapter
from packages.adapters.story_builder import HeuristicStoryBuilder
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun
from tests.unit.test_build_story_stage import JOB_ID, PRJ_ID, WS_ID, _seed_storage


class _CountingBuilder(HeuristicStoryBuilder):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def build(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        return super().build(**kwargs)


class _CrashOnceWorkflow(InMemoryWorkflowAdapter):
    """Raises on the first plan-pages enqueue, like a worker dying right after checkpointing."""

    def __init__(self) -> None:
        super().__init__()
        self.crashed = False

    def enqueue_stage(self, message: StageMessage) -> None:
        if message.stage == StageName.PLAN_PAGES and not self.crashed:
            self.crashed = True
            raise RuntimeError("worker terminated")
        super().enqueue_stage(message)


def _setup(
    workflow: InMemoryWorkflowAdapter, *, job_state: JobState = JobState.RUNNING
) -> tuple[StageRunner, InMemoryJobRepository, _CountingBuilder, StageMessage]:
    storage = InMemoryStorageAdapter()
    t_key, a_key, s_key = _seed_storage(storage)
    jobs = InMemoryJobRepository()
    jobs.create(
        Job(
            id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            idempotency_key="k",
            state=job_state,
            stages=[],
        )
    )
    builder = _CountingBuilder()
    runner = StageRunner(
        jobs=jobs,
        workflow=workflow,
        storage=storage,
        media=FFmpegMediaAdapter(),
        story_builder=builder,
    )
    message = StageMessage(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        stage=StageName.BUILD_STORY,
        idempotency_key=f"{JOB_ID}:build-story",
        payload={"transcript_key": t_key, "analysis_key": a_key, "speakers_key": s_key},
    )
    return runner, jobs, builder, message


def _story_stage(jobs: InMemoryJobRepository) -> StageRun:
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    return next(s for s in job.stages if s.stage == StageName.BUILD_STORY)


def test_replay_after_failed_publish_reuses_checkpointed_story_key() -> None:
    workflow = _CrashOnceWorkflow()
    runner, jobs, builder, message = _setup(workflow)

    with pytest.raises(RuntimeError, match="worker terminated"):
        runner.handle(message)
    checkpoint = _story_stage(jobs).output_key
    assert checkpoint is not None and builder.calls == 1

    runner.handle(message)

    assert builder.calls == 1, "replay must not build a second, divergent story"
    stage = _story_stage(jobs)
    assert stage.status == JobState.SUCCEEDED and stage.output_key == checkpoint
    [plan_msg] = workflow.enqueued
    assert plan_msg.stage == StageName.PLAN_PAGES
    assert plan_msg.payload["story_key"] == checkpoint
    assert plan_msg.payload["analysis_key"] == message.payload["analysis_key"]


def test_replay_never_reopens_a_job_a_later_stage_already_finished() -> None:
    workflow = InMemoryWorkflowAdapter()
    runner, jobs, builder, message = _setup(workflow, job_state=JobState.SUCCEEDED)
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.BUILD_STORY, status=JobState.RUNNING, output_key="ws/key.v1.json")
    )
    jobs.save(job)

    runner.handle(message)

    after = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert after is not None and after.state == JobState.SUCCEEDED
    assert _story_stage(jobs).status == JobState.SUCCEEDED and builder.calls == 0


def test_exhausted_delivery_keeps_checkpoint_when_page_plan_already_succeeded() -> None:
    runner, jobs, _, message = _setup(InMemoryWorkflowAdapter(), job_state=JobState.SUCCEEDED)
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.BUILD_STORY, status=JobState.RUNNING, output_key="ws/key.v1.json")
    )
    jobs.save(job)

    runner.fail_job(message, error_code="MaxDequeueExceeded")

    after = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert after is not None and after.state == JobState.SUCCEEDED
    stage = _story_stage(jobs)
    assert stage.status == JobState.SUCCEEDED and stage.output_key == "ws/key.v1.json"


def _stage_after_publish_then_die(jobs: InMemoryJobRepository, *, status: JobState) -> None:
    """State left by a worker killed after checkpointing and publishing, before SUCCEEDED."""
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.BUILD_STORY, status=status, output_key="ws/a.v1.json")
    )
    job.stages.append(StageRun(stage=StageName.PLAN_PAGES, status=JobState.RUNNING))
    jobs.save(job)


def test_redelivery_after_publish_does_not_reopen_failed_job_or_republish() -> None:
    workflow = InMemoryWorkflowAdapter()
    runner, jobs, builder, message = _setup(workflow, job_state=JobState.FAILED)
    _stage_after_publish_then_die(jobs, status=JobState.RUNNING)

    runner.handle(message)

    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.FAILED, "job state must be left alone"
    assert _story_stage(jobs).status == JobState.SUCCEEDED
    assert workflow.enqueued == [] and builder.calls == 0


def test_exhausted_delivery_after_publish_marks_stage_succeeded_without_failing_job() -> None:
    runner, jobs, _, message = _setup(InMemoryWorkflowAdapter())
    _stage_after_publish_then_die(jobs, status=JobState.RUNNING)

    runner.fail_job(message, error_code="MaxDequeueExceeded")

    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None and job.state == JobState.RUNNING
    assert _story_stage(jobs).status == JobState.SUCCEEDED


def test_exhausted_delivery_before_publish_republishes_checkpoint_instead_of_failing() -> None:
    workflow = InMemoryWorkflowAdapter()
    runner, jobs, _, message = _setup(workflow)
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(stage=StageName.BUILD_STORY, status=JobState.RUNNING, output_key="ws/a.v1.json")
    )
    jobs.save(job)

    runner.fail_job(message, error_code="MaxDequeueExceeded")

    after = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert after is not None and after.state == JobState.RUNNING
    assert _story_stage(jobs).status == JobState.SUCCEEDED
    [plan_msg] = workflow.enqueued
    assert plan_msg.payload["story_key"] == "ws/a.v1.json"


def test_stale_failure_write_cannot_erase_or_replace_a_recorded_checkpoint() -> None:
    _, jobs, _, _ = _setup(InMemoryWorkflowAdapter())
    job = jobs.get(workspace_id=WS_ID, job_id=JOB_ID)
    assert job is not None
    job.stages.append(
        StageRun(
            stage=StageName.BUILD_STORY, status=JobState.RUNNING, output_key="ws/first.v1.json"
        )
    )
    jobs.save(job)

    stale = Job(
        id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        idempotency_key="k",
        state=JobState.RUNNING,
        stages=[StageRun(stage=StageName.BUILD_STORY, status=JobState.FAILED, output_key=None)],
    )
    jobs.save(stale)
    other = Job(
        id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        idempotency_key="k",
        state=JobState.RUNNING,
        stages=[
            StageRun(stage=StageName.BUILD_STORY, status=JobState.RUNNING, output_key="ws/second")
        ],
    )
    jobs.save(other)

    assert _story_stage(jobs).output_key == "ws/first.v1.json"
