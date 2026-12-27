"""Speaker review: list detected speakers and confirm character mappings (PRD UN4)."""

from __future__ import annotations

from fastapi import APIRouter

from apps.api import speaker_review as review
from apps.api.dto import (
    ConfirmCharacterDTO,
    ConfirmSpeakersRequest,
    JobResponse,
    SpeakerClusterDTO,
    SpeakerMappingDTO,
    SpeakersResponse,
    to_job_response,
)
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import ContainerDep, WorkspaceDep
from packages.core.domain import StageName

speakers_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


@speakers_router.get(
    "/jobs/{job_id}/speakers",
    response_model=SpeakersResponse,
    responses={
        404: {"description": "Job not found."},
        409: {"description": "Speakers have not been identified yet."},
    },
)
def get_job_speakers(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> SpeakersResponse:
    """Return detected speaker clusters and any saved character mappings for a job."""
    job = review.require_job(container, workspace_id, job_id)
    raw = review.load_speakers_artifact(container, job)
    return SpeakersResponse(
        job_id=job.id,
        status=raw["status"],
        diarizer_id=raw["diarizer_id"],
        speakers=[SpeakerClusterDTO(**item) for item in raw.get("speakers", [])],
        characters=[ConfirmCharacterDTO(**item) for item in raw.get("characters", [])],
        mappings=[SpeakerMappingDTO(**item) for item in raw.get("mappings", [])],
        confirmed_at=raw.get("confirmed_at"),
    )


@speakers_router.post(
    "/jobs/{job_id}/confirm-speakers",
    response_model=JobResponse,
    responses={
        400: {"description": "Invalid character or speaker mapping."},
        404: {"description": "Job not found."},
        409: {"description": "Job is not awaiting speaker confirmation."},
        500: {"description": "Stored speakers artifact is corrupt."},
    },
)
def confirm_speakers(
    job_id: str,
    payload: ConfirmSpeakersRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> JobResponse:
    """Confirm speaker-to-character mappings and enqueue Stage 6 story building."""
    job = review.require_job(container, workspace_id, job_id)
    review.require_awaiting_confirmation(job)
    stage_run = review.find_stage(job, StageName.IDENTIFY_SPEAKERS)
    previous_key = stage_run.output_key if stage_run and stage_run.output_key else ""
    raw = review.load_speakers_artifact(container, job)
    transcript_key, analysis_key = review.extract_upstream_keys(job, raw)
    review.validate_confirmation(payload, {str(s["speaker_id"]) for s in raw.get("speakers", [])})
    confirmed_key = review.publish_confirmed(container, job, raw, payload)
    claimed = review.claim_confirmation(container, job, confirmed_key)
    review.enqueue_build_story(
        container,
        claimed,
        transcript_key=transcript_key,
        analysis_key=analysis_key,
        speakers_key=confirmed_key,
        previous_speakers_key=previous_key,
        signals=payload.signals,
    )
    return to_job_response(claimed)
