"""Direct-to-storage multipart upload lifecycle (init, complete, abort)."""

from __future__ import annotations

from uuid import uuid4

import structlog
from fastapi import APIRouter, HTTPException, Response, status

from apps.api.dependencies import Container
from apps.api.dto import (
    CompleteUploadRequest,
    CompleteUploadResponse,
    InitUploadRequest,
    InitUploadResponse,
    PresignedPartDTO,
)
from apps.api.job_starter import create_initial_job
from apps.api.openapi import COMMON_ERRORS
from apps.api.routers.deps import (
    ContainerDep,
    WorkspaceDep,
    require_owned_object_key,
    require_project,
)
from packages.core.domain import CompletedPart, SourceAsset, build_tenant_object_key

logger = structlog.get_logger("comixlab.api")

uploads_router = APIRouter(prefix="/v1/projects", tags=["projects"], responses=COMMON_ERRORS)


def _max_upload_bytes(container: Container) -> int:
    return container.settings.media_max_upload_mb * 1024 * 1024


def _finalize_multipart(
    container: Container, upload_id: str, payload: CompleteUploadRequest
) -> int:
    """Complete the multipart upload and return the stored size, mapping failures to HTTP."""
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
    if verified_size > _max_upload_bytes(container):
        # Declared size at init is client-supplied; enforce on the stored object.
        logger.warning("upload_complete_oversize", upload_id=upload_id, size=verified_size)
        raise HTTPException(status_code=413, detail="Uploaded object exceeds max size")
    return verified_size


def _replayed_completion(
    container: Container, workspace_id: str, project_id: str, upload_id: str, object_key: str
) -> CompleteUploadResponse | None:
    """Return the original result when this upload was already completed (client retry)."""
    existing = container.jobs.get_by_idempotency_key(
        workspace_id=workspace_id, project_id=project_id, idempotency_key=f"upload:{upload_id}"
    )
    if existing is None:
        return None
    asset = container.projects.get_latest_asset(workspace_id=workspace_id, project_id=project_id)
    if asset is None or asset.object_key != object_key:
        raise HTTPException(status_code=409, detail="Upload already completed")
    return CompleteUploadResponse(
        asset_id=asset.id, object_key=asset.object_key, job_id=existing.id
    )


@uploads_router.post(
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
    require_project(container, workspace_id=workspace_id, project_id=project_id)
    if payload.size_bytes > _max_upload_bytes(container):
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


@uploads_router.post(
    "/{project_id}/uploads/{upload_id}/complete",
    response_model=CompleteUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        400: {"description": "Parts or object key rejected."},
        404: {"description": "Project or upload not found."},
        409: {"description": "Upload already completed with a different object."},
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
    """Finalize multipart upload, record SourceAsset, and enqueue validation stage.

    Idempotent: repeating a completed upload returns the original asset and job.
    """
    require_project(container, workspace_id=workspace_id, project_id=project_id)
    require_owned_object_key(workspace_id, project_id, payload.object_key)
    replay = _replayed_completion(
        container, workspace_id, project_id, upload_id, payload.object_key
    )
    if replay is not None:
        return replay
    verified_size = _finalize_multipart(container, upload_id, payload)
    asset = SourceAsset(
        id=f"src_{uuid4().hex[:16]}",
        workspace_id=workspace_id,
        project_id=project_id,
        object_key=payload.object_key,
        content_type="video/mp4",
        size_bytes=verified_size,
    )
    container.projects.save_asset(asset)
    job = create_initial_job(
        container,
        workspace_id=workspace_id,
        project_id=project_id,
        idempotency_key=f"upload:{upload_id}",
        payload={"asset_id": asset.id, "object_key": asset.object_key},
    )
    return CompleteUploadResponse(asset_id=asset.id, object_key=asset.object_key, job_id=job.id)


@uploads_router.delete("/{project_id}/uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def abort_upload(
    project_id: str,
    upload_id: str,
    object_key: str,
    workspace_id: WorkspaceDep,
    container: ContainerDep,
) -> Response:
    """Abort an incomplete multipart upload."""
    require_project(container, workspace_id=workspace_id, project_id=project_id)
    require_owned_object_key(workspace_id, project_id, object_key)
    container.storage.abort_multipart_upload(
        bucket=container.settings.media_source_bucket,
        object_key=object_key,
        upload_id=upload_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
