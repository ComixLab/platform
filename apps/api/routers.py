"""Thin FastAPI route handlers delegating domain work to Ports."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from apps.api.dependencies import Container, get_container, get_workspace_id
from apps.api.dto import (
    CompleteUploadRequest,
    CompleteUploadResponse,
    ConfirmCharacterDTO,
    ConfirmSpeakersRequest,
    CreateProjectRequest,
    InitUploadRequest,
    InitUploadResponse,
    JobResponse,
    PresignedPartDTO,
    ProjectResponse,
    SpeakerClusterDTO,
    SpeakerMappingDTO,
    SpeakersResponse,
    to_job_response,
)
from apps.api.openapi import COMMON_ERRORS
from packages.core.domain import (
    CompletedPart,
    Job,
    JobState,
    Project,
    SourceAsset,
    StageMessage,
    StageName,
    StageRun,
    build_tenant_object_key,
    is_tenant_job_artifact_key,
    is_tenant_source_key,
    utc_now,
)
from packages.core.errors import StorageObjectNotFoundError

logger = structlog.get_logger("comixlab.api")

ContainerDep = Annotated[Container, Depends(get_container)]
WorkspaceDep = Annotated[str, Depends(get_workspace_id)]

health_router = APIRouter(tags=["health"])
projects_router = APIRouter(prefix="/v1/projects", tags=["projects"], responses=COMMON_ERRORS)
jobs_router = APIRouter(prefix="/v1", tags=["jobs"], responses=COMMON_ERRORS)


def _require_project(container: Container, *, workspace_id: str, project_id: str) -> Project:
    project = container.projects.get(workspace_id=workspace_id, project_id=project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _require_owned_object_key(workspace_id: str, project_id: str, object_key: str) -> None:
    """Reject object keys outside the caller's tenant/project source prefix."""
    if not is_tenant_source_key(workspace_id, project_id, object_key):
        raise HTTPException(status_code=400, detail="object_key does not belong to this project")


def _find_stage(job: Job, stage: StageName) -> StageRun | None:
    for item in job.stages:
        if item.stage == stage:
            return item
    return None


def _load_speakers_artifact(container: Container, job: Job) -> tuple[str, dict[str, Any]]:
    """Download and parse speakers.v1.json for a job whose Stage 5 has written output."""
    stage_run = _find_stage(job, StageName.IDENTIFY_SPEAKERS)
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
    return stage_run.output_key, raw


def _validate_speaker_confirmation(
    payload: ConfirmSpeakersRequest,
    detected_speaker_ids: set[str],
) -> None:
    """Ensure confirmed character IDs and speaker mappings are internally consistent."""
    character_ids: set[str] = set()
    for char in payload.characters:
        if char.id in character_ids:
            raise HTTPException(status_code=400, detail=f"Duplicate character id: {char.id}")
        character_ids.add(char.id)

    seen_speakers: set[str] = set()
    for mapping in payload.mappings:
        if mapping.speaker_id in seen_speakers:
            raise HTTPException(
                status_code=400, detail=f"Duplicate speaker_id in mappings: {mapping.speaker_id}"
            )
        seen_speakers.add(mapping.speaker_id)
        if mapping.speaker_id not in detected_speaker_ids:
            raise HTTPException(status_code=400, detail=f"Unknown speaker_id: {mapping.speaker_id}")
        if mapping.character_id is not None and mapping.character_id not in character_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown character_id in mapping: {mapping.character_id}",
            )
    # Every detected speaker needs an explicit decision (character_id may be null to skip),
    # otherwise an empty body would silently close the review.
    unmapped = sorted(detected_speaker_ids - seen_speakers)
    if unmapped:
        raise HTTPException(
            status_code=400, detail=f"Missing mapping for speaker_id: {', '.join(unmapped)}"
        )


def _create_initial_job(
    container: Container,
    *,
    workspace_id: str,
    project_id: str,
    idempotency_key: str,
    payload: dict[str, object] | None = None,
) -> Job:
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
            payload=payload or {},
        )
    )
    return job


@health_router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@health_router.get("/readyz")
def readyz(container: ContainerDep) -> dict[str, str]:
    """Readiness probe reporting active environment."""
    return {"status": "ready", "env": container.settings.env}


@projects_router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: CreateProjectRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> ProjectResponse:
    """Create a tenant-scoped project and store rights attestation."""
    project = Project(
        id=f"prj_{uuid4().hex[:16]}",
        workspace_id=workspace_id,
        title=payload.title,
        description=payload.description,
        rights_attested=payload.rights_attested,
        rights_attestation_version=payload.rights_attestation_version,
        character_notes=payload.character_notes,
        style_notes=payload.style_notes,
    )
    container.projects.create(project)
    return ProjectResponse(
        id=project.id,
        workspace_id=project.workspace_id,
        title=project.title,
        description=project.description,
        rights_attested=project.rights_attested,
        rights_attestation_version=project.rights_attestation_version,
        created_at=project.created_at,
    )


@projects_router.post(
    "/{project_id}/uploads/init",
    response_model=InitUploadResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"description": "Project not found."},
        413: {"description": "Declared size exceeds the upload limit."},
    },
)
def init_upload(
    project_id: str,
    payload: InitUploadRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> InitUploadResponse:
    """Initialize a direct-to-storage multipart upload with tenant-prefixed key."""
    _require_project(container, workspace_id=workspace_id, project_id=project_id)
    max_bytes = container.settings.media_max_upload_mb * 1024 * 1024
    if payload.size_bytes > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Upload exceeds max size of {container.settings.media_max_upload_mb} MB",
        )

    try:
        object_key = build_tenant_object_key(
            workspace_id, project_id, payload.filename, upload_token=uuid4().hex[:12]
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    init = container.storage.init_multipart_upload(
        bucket=container.settings.media_source_bucket,
        object_key=object_key,
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
        part_size_bytes=payload.part_size_bytes,
    )
    return InitUploadResponse(
        upload_id=init.upload_id,
        object_key=init.object_key,
        bucket=init.bucket,
        expires_in_seconds=init.expires_in_seconds,
        parts=[
            PresignedPartDTO(part_number=part.part_number, upload_url=part.upload_url)
            for part in init.parts
        ],
    )


@projects_router.post(
    "/{project_id}/uploads/{upload_id}/complete",
    response_model=CompleteUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Parts or object key rejected."},
        404: {"description": "Project or upload not found."},
        413: {"description": "Stored object exceeds the upload limit."},
    },
)
def complete_upload(
    project_id: str,
    upload_id: str,
    payload: CompleteUploadRequest,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> CompleteUploadResponse:
    """Finalize multipart upload, record SourceAsset, and enqueue validation stage."""
    _require_project(container, workspace_id=workspace_id, project_id=project_id)
    _require_owned_object_key(workspace_id, project_id, payload.object_key)
    max_bytes = container.settings.media_max_upload_mb * 1024 * 1024
    try:
        verified_size = container.storage.complete_multipart_upload(
            bucket=container.settings.media_source_bucket,
            object_key=payload.object_key,
            upload_id=upload_id,
            parts=[CompletedPart(part_number=p.part_number, etag=p.etag) for p in payload.parts],
        )
    except KeyError as exc:
        logger.warning("upload_complete_not_found", upload_id=upload_id, error=str(exc))
        raise HTTPException(status_code=404, detail="Upload not found") from exc
    except ValueError as exc:
        logger.warning("upload_complete_rejected", upload_id=upload_id, error=str(exc))
        raise HTTPException(status_code=400, detail="Invalid upload completion request") from exc

    if verified_size > max_bytes:
        # Declared size at init is client-supplied; enforce on the stored object.
        logger.warning("upload_complete_oversize", upload_id=upload_id, size=verified_size)
        raise HTTPException(status_code=413, detail="Uploaded object exceeds max size")

    asset = SourceAsset(
        id=f"src_{uuid4().hex[:16]}",
        workspace_id=workspace_id,
        project_id=project_id,
        object_key=payload.object_key,
        content_type="video/mp4",
        size_bytes=verified_size,
    )
    container.projects.save_asset(asset)
    job = _create_initial_job(
        container,
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=f"upload:{upload_id}",
        payload={"asset_id": asset.id, "object_key": asset.object_key},
    )
    return CompleteUploadResponse(asset_id=asset.id, object_key=asset.object_key, job_id=job.id)


@projects_router.delete("/{project_id}/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def abort_upload(
    project_id: str,
    upload_id: str,
    object_key: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> Response:
    """Abort an incomplete multipart upload."""
    _require_project(container, workspace_id=workspace_id, project_id=project_id)
    _require_owned_object_key(workspace_id, project_id, object_key)
    container.storage.abort_multipart_upload(
        bucket=container.settings.media_source_bucket,
        object_key=object_key,
        upload_id=upload_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@jobs_router.post(
    "/projects/{project_id}/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"description": "Project not found."},
        409: {"description": "No source video uploaded yet."},
    },
)
def start_job(
    project_id: str,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> JobResponse:
    """Start a generation job idempotently via Idempotency-Key."""
    _require_project(container, workspace_id=workspace_id, project_id=project_id)
    existing = container.jobs.get_by_idempotency_key(
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        return to_job_response(existing)

    asset = container.projects.get_latest_asset(workspace_id=workspace_id, project_id=project_id)
    if asset is None:
        raise HTTPException(status_code=409, detail="Upload a source video before starting a job")
    job = _create_initial_job(
        container,
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=idempotency_key,
        payload={"asset_id": asset.id, "object_key": asset.object_key},
    )
    return to_job_response(job)


@jobs_router.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    responses={404: {"description": "Job not found."}},
)
def get_job(
    job_id: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> JobResponse:
    """Fetch tenant-scoped job progress and stage checkpoints."""
    job = container.jobs.get(workspace_id=workspace_id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return to_job_response(job)


@jobs_router.get(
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
    job = container.jobs.get(workspace_id=workspace_id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    _, raw = _load_speakers_artifact(container, job)
    return SpeakersResponse(
        job_id=job.id,
        status=raw["status"],
        diarizer_id=raw["diarizer_id"],
        speakers=[SpeakerClusterDTO(**item) for item in raw.get("speakers", [])],
        characters=[ConfirmCharacterDTO(**item) for item in raw.get("characters", [])],
        mappings=[SpeakerMappingDTO(**item) for item in raw.get("mappings", [])],
        confirmed_at=raw.get("confirmed_at"),
    )


@jobs_router.post(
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
    """Confirm speaker-to-character mappings and advance the job out of waiting_for_user."""
    job = container.jobs.get(workspace_id=workspace_id, job_id=job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    stage_run = _find_stage(job, StageName.IDENTIFY_SPEAKERS)
    if (
        job.state != JobState.WAITING_FOR_USER
        or stage_run is None
        or stage_run.status != JobState.WAITING_FOR_USER
    ):
        raise HTTPException(status_code=409, detail="Job is not awaiting speaker confirmation")

    _, raw = _load_speakers_artifact(container, job)
    detected_ids = {str(item["speaker_id"]) for item in raw.get("speakers", [])}
    _validate_speaker_confirmation(payload, detected_ids)

    raw["status"] = "confirmed"
    raw["characters"] = [c.model_dump() for c in payload.characters]
    raw["mappings"] = [m.model_dump() for m in payload.mappings]
    raw["confirmed_at"] = utc_now().isoformat()

    # Write to a fresh immutable key BEFORE committing DB state so storage failures remain
    # retryable and concurrent losing requests can never overwrite the winner's artifact.
    confirmed_key = (
        f"{job.workspace_id}/{job.project_id}/speakers/"
        f"{job.id}/speakers.confirmed.{uuid4().hex[:12]}.v1.json"
    )

    with tempfile.TemporaryDirectory(prefix="cxl_api_spk_write_") as tmp_dir:
        src = Path(tmp_dir) / "speakers.v1.json"
        src.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        container.storage.upload_file(
            bucket=container.settings.media_story_bucket,
            object_key=confirmed_key,
            src_path=src,
            content_type="application/json",
        )

    claimed = container.jobs.transition_waiting_stage(
        workspace_id=workspace_id,
        job_id=job_id,
        stage=StageName.IDENTIFY_SPEAKERS,
        new_stage_status=JobState.SUCCEEDED,
        new_job_state=JobState.SUCCEEDED,
        new_output_key=confirmed_key,
    )
    if claimed is None:
        raise HTTPException(status_code=409, detail="Job is not awaiting speaker confirmation")
    return to_job_response(claimed)
