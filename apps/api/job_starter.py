"""Create a job and enqueue its first stage (shared by upload completion and job start)."""

from __future__ import annotations

from uuid import uuid4

from apps.api.dependencies import Container
from packages.adapters.observability import with_trace_context
from packages.core.domain import Job, JobState, StageMessage, StageName, StageRun


def create_initial_job(
    container: Container,
    *,
    workspace_id: str,
    project_id: str,
    idempotency_key: str,
    payload: dict[str, object] | None = None,
) -> Job:
    """Persist a QUEUED job and enqueue VALIDATE; return the winner of an idempotency race."""
    job = Job(
        id=f"job_{uuid4().hex[:16]}",
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=idempotency_key,
        state=JobState.QUEUED,
        stages=[StageRun(stage=StageName.VALIDATE), StageRun(stage=StageName.NORMALIZE)],
    )
    stored = container.jobs.create(job)
    if stored.id != job.id:
        # Lost an idempotency race: the winner already enqueued its stage.
        return stored
    container.workflow.enqueue_stage(
        StageMessage(
            job_id=job.id,
            workspace_id=workspace_id,
            project_id=project_id,
            stage=StageName.VALIDATE,
            idempotency_key=f"{job.id}:validate",
            payload=with_trace_context(payload or {}, queue=StageName.VALIDATE.value),
        )
    )
    return job
