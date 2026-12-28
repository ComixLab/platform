"""Speaker review use-cases: load the Stage 5 artifact, validate and publish a confirmation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import structlog
from fastapi import HTTPException

from apps.api.dependencies import Container
from apps.api.dto import ConfirmSpeakersRequest
from apps.api.story_dto import StorySignalsDTO
from packages.adapters.observability import with_trace_context
from packages.core.domain import (
    Job,
    JobState,
    StageMessage,
    StageName,
    StageRun,
    is_tenant_job_artifact_key,
    utc_now,
)
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")


def find_stage(job: Job, stage: StageName) -> StageRun | None:
    """Return the job's StageRun for ``stage`` if present."""
    return next((item for item in job.stages if item.stage == stage), None)


def require_job(container: Container, workspace_id: str, job_id: str) -> Job:
    """Return the tenant's job or raise 404."""
    job = container.jobs.get(workspace_id=workspace_id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def require_awaiting_confirmation(job: Job) -> None:
    """Raise 409 unless both the job and the speaker stage are WAITING_FOR_USER."""
    stage_run = find_stage(job, StageName.IDENTIFY_SPEAKERS)
    if (
        job.state != JobState.WAITING_FOR_USER
        or stage_run is None
        or stage_run.status != JobState.WAITING_FOR_USER
    ):
        raise HTTPException(status_code=409, detail="Job is not awaiting speaker confirmation")


def load_speakers_artifact(container: Container, job: Job) -> dict[str, Any]:
    """Download and parse the speakers document Stage 5 wrote for ``job``."""
    stage_run = find_stage(job, StageName.IDENTIFY_SPEAKERS)
    if stage_run is None or not stage_run.output_key:
        raise HTTPException(status_code=409, detail="Speakers have not been identified yet")
    if not is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "speakers", stage_run.output_key
    ):
        raise HTTPException(status_code=409, detail="Invalid speakers artifact key")

    with tempfile.TemporaryDirectory(prefix="cxl_api_spk_") as tmp_dir:
        dest = Path(tmp_dir) / "speakers.v1.json"
        try:
            container.storage.download_file(
                bucket=container.settings.media_story_bucket,
                object_key=stage_run.output_key,
                dest_path=dest,
            )
        except (StorageObjectNotFoundError, FileNotFoundError) as exc:
            raise HTTPException(status_code=409, detail="Speakers artifact is unavailable") from exc
        try:
            raw: dict[str, Any] = json.loads(dest.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            logger.error("speakers_artifact_corrupt", job_id=job.id)
            raise HTTPException(status_code=500, detail="Speakers artifact is corrupt") from exc
    return raw


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=400, detail=detail)


def _character_ids(payload: ConfirmSpeakersRequest) -> set[str]:
    ids: set[str] = set()
    for char in payload.characters:
        if char.id in ids:
            raise _bad_request(f"Duplicate character id: {char.id}")
        ids.add(char.id)
    return ids


def validate_confirmation(payload: ConfirmSpeakersRequest, detected_speaker_ids: set[str]) -> None:
    """Ensure confirmed characters and speaker mappings are internally consistent."""
    character_ids = _character_ids(payload)
    seen: set[str] = set()
    for mapping in payload.mappings:
        if mapping.speaker_id in seen:
            raise _bad_request(f"Duplicate speaker_id in mappings: {mapping.speaker_id}")
        seen.add(mapping.speaker_id)
        if mapping.speaker_id not in detected_speaker_ids:
            raise _bad_request(f"Unknown speaker_id: {mapping.speaker_id}")
        if mapping.character_id is not None and mapping.character_id not in character_ids:
            raise _bad_request(f"Unknown character_id in mapping: {mapping.character_id}")
    # Every detected speaker needs an explicit decision (character_id may be null to skip),
    # otherwise an empty body would silently close the review.
    unmapped = sorted(detected_speaker_ids - seen)
    if unmapped:
        raise _bad_request(f"Missing mapping for speaker_id: {', '.join(unmapped)}")


def extract_upstream_keys(job: Job, raw: dict[str, Any]) -> tuple[str, str]:
    """Validate and return (transcript_key, analysis_key) embedded in the Stage 5 artifact."""
    transcript_key = str(raw.get("transcript_key", "")).strip()
    analysis_key = str(raw.get("analysis_key", "")).strip()
    valid_t = is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "transcripts", transcript_key
    )
    valid_a = is_tenant_job_artifact_key(
        job.workspace_id, job.project_id, job.id, "analysis", analysis_key
    )
    if not valid_t or not valid_a:
        logger.error("speakers_artifact_invalid_upstream_keys", job_id=job.id)
        raise HTTPException(status_code=500, detail="Speakers artifact has invalid upstream keys")
    return transcript_key, analysis_key


def publish_confirmed(
    container: Container, job: Job, raw: dict[str, Any], payload: ConfirmSpeakersRequest
) -> str:
    """Write the confirmed document to a fresh immutable key and return that key.

    Written BEFORE the DB claim so storage failures stay retryable and a losing concurrent
    request can never overwrite the winner's artifact.
    """
    document = {
        **raw,
        "status": "confirmed",
        "characters": [c.model_dump() for c in payload.characters],
        "mappings": [m.model_dump() for m in payload.mappings],
        "confirmed_at": utc_now().isoformat(),
    }
    confirmed_key = (
        f"{job.workspace_id}/{job.project_id}/speakers/"
        f"{job.id}/speakers.confirmed.{uuid4().hex[:12]}.v1.json"
    )
    with tempfile.TemporaryDirectory(prefix="cxl_api_spk_write_") as tmp_dir:
        src = Path(tmp_dir) / "speakers.v1.json"
        src.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        container.storage.upload_file(
            bucket=container.settings.media_story_bucket,
            object_key=confirmed_key,
            src_path=src,
            content_type="application/json",
        )
    return confirmed_key


def claim_confirmation(container: Container, job: Job, confirmed_key: str) -> Job:
    """Atomically move the waiting stage to SUCCEEDED and job to RUNNING; 409 if lost race."""
    claimed = container.jobs.transition_waiting_stage(
        workspace_id=job.workspace_id,
        job_id=job.id,
        stage=StageName.IDENTIFY_SPEAKERS,
        new_stage_status=JobState.SUCCEEDED,
        new_job_state=JobState.RUNNING,
        new_output_key=confirmed_key,
    )
    if claimed is None:
        raise HTTPException(status_code=409, detail="Job is not awaiting speaker confirmation")
    return claimed


def enqueue_build_story(
    container: Container,
    job: Job,
    *,
    transcript_key: str,
    analysis_key: str,
    speakers_key: str,
    previous_speakers_key: str,
    signals: StorySignalsDTO | None,
) -> None:
    """Enqueue Stage 6 or revert the job back to WAITING_FOR_USER so the user can retry."""
    payload: dict[str, Any] = {
        "transcript_key": transcript_key,
        "analysis_key": analysis_key,
        "speakers_key": speakers_key,
    }
    if signals is not None:
        payload["signals"] = signals.model_dump(exclude_none=True)
    msg = StageMessage(
        job_id=job.id,
        workspace_id=job.workspace_id,
        project_id=job.project_id,
        stage=StageName.BUILD_STORY,
        idempotency_key=f"{job.id}:build-story",
        payload=with_trace_context(payload, queue=StageName.BUILD_STORY.value),
    )
    try:
        container.workflow.enqueue_stage(msg)
    except Exception as exc:
        logger.error("build_story_enqueue_failed", job_id=job.id, error_type=type(exc).__name__)
        _revert_after_failed_enqueue(container, job, speakers_key, previous_speakers_key)
        raise HTTPException(
            status_code=503,
            detail="Failed to enqueue story building stage. Please try again.",
        ) from exc


_REVERT_ATTEMPTS = 3


def _revert_after_failed_enqueue(
    container: Container, job: Job, speakers_key: str, previous_speakers_key: str
) -> None:
    """Reopen confirmation after a failed enqueue; never mask the caller's 503.

    Retried because a failed revert strands the job RUNNING with no queued message. A ``None``
    result means concurrent progress (job moved on), so it is logged and not retried.
    """
    for attempt in range(1, _REVERT_ATTEMPTS + 1):
        try:
            reverted = container.jobs.revert_stage_to_waiting(
                workspace_id=job.workspace_id,
                job_id=job.id,
                stage=StageName.IDENTIFY_SPEAKERS,
                expected_output_key=speakers_key,
                previous_output_key=previous_speakers_key,
            )
        except Exception as exc:
            logger.error(
                "build_story_revert_failed",
                job_id=job.id,
                attempt=attempt,
                error_type=type(exc).__name__,
            )
            continue
        if reverted is None:
            logger.warning("build_story_revert_skipped", job_id=job.id)
        return
    logger.critical("build_story_revert_exhausted_job_stuck", job_id=job.id)
