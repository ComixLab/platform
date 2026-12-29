"""Durable stage-output checkpoint: the retryable record behind a stage handoff (ADR-0013)."""

from __future__ import annotations

from apps.worker.events import log_event
from apps.worker.handoff import StageHandoff
from packages.core.domain import Job, JobState, StageMessage, StageRun
from packages.core.ports import JobRepositoryPort


def record_output(
    jobs: JobRepositoryPort, job: Job, stage_run: StageRun, *, output_key: str, cache_key: str
) -> str:
    """Save ``output_key`` before it is published and return the key that is actually recorded.

    The repository keeps the first key ever recorded for a stage, so when a concurrent duplicate
    delivery got there first the persisted key wins. Publishing the returned key (not the one
    just built) keeps every downstream stage on the artifact the checkpoint names.
    """
    stage_run.cache_key = cache_key
    stage_run.output_key = output_key
    jobs.save(job)
    saved = jobs.get(workspace_id=job.workspace_id, job_id=job.id)
    stages = saved.stages if saved is not None else []
    persisted = next((s.output_key for s in stages if s.stage == stage_run.stage), None)
    if persisted:
        stage_run.output_key = persisted
    return stage_run.output_key


def settle_checkpointed(
    jobs: JobRepositoryPort,
    handoff: StageHandoff,
    job: Job,
    stage_run: StageRun,
    message: StageMessage,
    *,
    republish: bool = False,
) -> bool:
    """Close a stage that checkpointed its output but never recorded success.

    If the follow-on stage already ran (or the job finished) the handoff was delivered, so
    only this stage is marked SUCCEEDED and the job state is left alone. With ``republish``
    (retries exhausted, nobody will redeliver) an undelivered handoff is published first.
    """
    if not stage_run.output_key or stage_run.status not in (JobState.RUNNING, JobState.FAILED):
        return False
    delivered = job.state == JobState.SUCCEEDED or handoff.delivered(job, message.stage)
    if not delivered and not (republish and handoff.resume(job, stage_run, message)):
        return False
    stage_run.status = JobState.SUCCEEDED
    stage_run.error_code = None
    jobs.save(job)
    log_event(message, "stage_handoff_settled", output_key=stage_run.output_key)
    return True
