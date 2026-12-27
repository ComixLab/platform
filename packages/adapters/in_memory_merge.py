"""Stage-checkpoint merge rules for the in-memory job repository (mirrors Postgres sync_stages)."""

from __future__ import annotations

from packages.core.domain import JobState, StageRun


def merge_stage_runs(existing: list[StageRun], incoming: list[StageRun]) -> list[StageRun]:
    """Merge a writer's stages into the stored ones without regressing recorded progress.

    SUCCEEDED stages never change, WAITING_FOR_USER only moves to SUCCEEDED, and the first
    recorded ``output_key`` (with its ``cache_key``) is kept, so a stale or duplicate writer
    cannot erase or replace a checkpoint (ADR-0013).
    """
    by_stage = {s.stage: s for s in existing}
    merged = list(existing)
    for stage in incoming:
        prev = by_stage.get(stage.stage)
        if prev is None:
            merged.append(stage)
            by_stage[stage.stage] = stage
        elif prev.status == JobState.SUCCEEDED or (
            prev.status == JobState.WAITING_FOR_USER and stage.status != JobState.SUCCEEDED
        ):
            continue
        else:
            prev.status = stage.status
            prev.attempt = max(prev.attempt, stage.attempt)
            if prev.output_key is None:
                prev.cache_key = stage.cache_key
                prev.output_key = stage.output_key
            prev.error_code = stage.error_code
    return merged
