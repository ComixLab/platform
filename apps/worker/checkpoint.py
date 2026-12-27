"""Durable stage-output checkpoint: the retryable record behind a stage handoff (ADR-0013)."""

from __future__ import annotations

from packages.core.domain import Job, StageRun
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
