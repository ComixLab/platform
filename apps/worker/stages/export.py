"""Stage 10 (comixlab.render.export) handler: render PDF, PNG, and ZIP comic exports."""

from __future__ import annotations

import dataclasses
import tempfile
import uuid
from pathlib import Path
from typing import cast

from apps.worker.stages.common import (
    download_json_object,
    payload_str,
    require_artifact_key,
    sha256_files,
    upload_json_document,
)
from apps.worker.stages.publication_parsing import parse_publication
from packages.core.domain import (
    DEFAULT_EXPORT_FORMATS,
    DEFAULT_EXPORT_TARGET,
    DEFAULT_EXPORTER_TIMEOUT_S,
    EXPORT_SCHEMA_VERSION,
    VALID_EXPORT_FORMATS,
    VALID_EXPORT_TARGETS,
    ExportArtifact,
    ExportDocument,
    ExportFormat,
    ExportRequest,
    ExportTarget,
    PublicationDocument,
    RenderedExportFile,
    StageMessage,
    export_document_to_dict,
    is_tenant_job_artifact_key,
    utc_now,
)
from packages.core.errors import PermanentStageError, StorageObjectNotFoundError
from packages.core.ports import PublicationExporterPort, StoragePort


@dataclasses.dataclass(frozen=True)
class ExportStageResult:
    """Summary returned by ``run_export_stage`` for checkpointing and structured logs."""

    export_id: str
    export_key: str
    cache_key: str
    exporter_id: str
    target: ExportTarget
    page_count: int
    artifact_count: int
    total_bytes: int


def _resolve_formats(
    message: StageMessage, default_formats: tuple[ExportFormat, ...]
) -> tuple[ExportFormat, ...]:
    raw = message.payload.get("formats")
    if raw is None:
        return default_formats
    if not isinstance(raw, list) or not raw:
        raise PermanentStageError("Payload 'formats' must be a non-empty list")
    parsed: list[ExportFormat] = []
    for item in raw:
        if not isinstance(item, str) or item not in VALID_EXPORT_FORMATS:
            raise PermanentStageError(f"Unsupported export format: {item!r}")
        parsed.append(cast(ExportFormat, item))
    return tuple(dict.fromkeys(parsed))


def _resolve_target(message: StageMessage, default_target: ExportTarget) -> ExportTarget:
    raw = payload_str(message, "target")
    if not raw:
        return default_target
    if raw not in VALID_EXPORT_TARGETS:
        raise PermanentStageError(f"Unsupported export target: {raw!r}")
    return cast(ExportTarget, raw)


def _validate_publication_ownership(message: StageMessage, pub: PublicationDocument) -> None:
    expected = (message.workspace_id, message.project_id, message.job_id)
    if (pub.workspace_id, pub.project_id, pub.job_id) != expected:
        raise PermanentStageError("PublicationDocument tenant/job mismatch")
    for page in pub.pages:
        for panel in page.panels:
            if not is_tenant_job_artifact_key(
                message.workspace_id, message.project_id, message.job_id, "panels", panel.image_key
            ):
                raise PermanentStageError(f"Invalid panel image_key: {panel.image_key!r}")


def _download_panel_images(
    storage: StoragePort,
    *,
    panel_bucket: str,
    publication: PublicationDocument,
    work_dir: Path,
) -> dict[str, Path]:
    img_dir = work_dir / "panels"
    img_dir.mkdir(parents=True, exist_ok=True)
    panel_images: dict[str, Path] = {}
    for page in publication.pages:
        for panel in page.panels:
            # Index-based name: panel_id comes from the document and must not shape a path.
            dest = img_dir / f"panel_{len(panel_images):05d}.jpg"
            try:
                storage.download_file(
                    bucket=panel.image_bucket or panel_bucket,
                    object_key=panel.image_key,
                    dest_path=dest,
                )
            except (StorageObjectNotFoundError, FileNotFoundError) as exc:
                raise PermanentStageError(
                    f"Missing stylized panel asset: {panel.image_key!r}"
                ) from exc
            panel_images[panel.panel_id] = dest
    return panel_images


def _upload_rendered_artifacts(
    storage: StoragePort,
    *,
    exports_bucket: str,
    message: StageMessage,
    export_id: str,
    files: tuple[RenderedExportFile, ...],
) -> tuple[ExportArtifact, ...]:
    prefix = f"{message.workspace_id}/{message.project_id}/exports/{message.job_id}"
    artifacts: list[ExportArtifact] = []
    for item in files:
        object_key = f"{prefix}/{export_id}.{item.format}"
        storage.upload_file(
            bucket=exports_bucket,
            object_key=object_key,
            src_path=item.local_path,
            content_type=item.content_type,
        )
        artifacts.append(
            ExportArtifact(
                format=item.format,
                object_key=object_key,
                content_type=item.content_type,
                size_bytes=item.size_bytes,
                sha256=item.sha256,
                page_count=item.page_count,
            )
        )
    return tuple(artifacts)


def _export_manifest_key(workspace_id: str, project_id: str, job_id: str) -> str:
    token = uuid.uuid4().hex[:12]
    return f"{workspace_id}/{project_id}/exports/{job_id}/export.{token}.v1.json"


def _build_export_document(
    message: StageMessage,
    *,
    export_id: str,
    publication: PublicationDocument,
    publication_key: str,
    exporter_id: str,
    target: ExportTarget,
    artifacts: tuple[ExportArtifact, ...],
) -> ExportDocument:
    return ExportDocument(
        schema_version=EXPORT_SCHEMA_VERSION,
        export_id=export_id,
        publication_id=publication.publication_id,
        job_id=message.job_id,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        publication_key=publication_key,
        exporter_id=exporter_id,
        target=target,
        page_format=publication.page_spec.format_preset,
        dpi=publication.page_spec.dpi,
        page_count=len(publication.pages),
        artifacts=artifacts,
        created_at=utc_now().isoformat(),
    )


def _finalize_export(
    message: StageMessage,
    *,
    storage: StoragePort,
    story_bucket: str,
    doc: ExportDocument,
    cache_key: str,
    work_dir: Path,
) -> ExportStageResult:
    manifest_key = _export_manifest_key(message.workspace_id, message.project_id, message.job_id)
    upload_json_document(
        storage, bucket=story_bucket, object_key=manifest_key,
        document=export_document_to_dict(doc), work_dir=work_dir,
    )
    return ExportStageResult(
        export_id=doc.export_id, export_key=manifest_key, cache_key=cache_key,
        exporter_id=doc.exporter_id, target=doc.target, page_count=doc.page_count,
        artifact_count=len(doc.artifacts), total_bytes=sum(a.size_bytes for a in doc.artifacts),
    )


def _export_in_workdir(
    message: StageMessage,
    *,
    storage: StoragePort,
    exporter: PublicationExporterPort,
    buckets: tuple[str, str, str],
    publication_key: str,
    formats: tuple[ExportFormat, ...],
    target: ExportTarget,
    timeout_seconds: float,
    work_dir: Path,
) -> ExportStageResult:
    story_bucket, panel_bucket, exports_bucket = buckets
    pub_path = work_dir / "publication.v1.json"
    raw_pub = download_json_object(storage, bucket=story_bucket, key=publication_key, dest=pub_path)
    publication = parse_publication(raw_pub)
    _validate_publication_ownership(message, publication)
    panel_images = _download_panel_images(
        storage, panel_bucket=panel_bucket, publication=publication, work_dir=work_dir
    )
    cache_key = sha256_files((pub_path,), "export", exporter.exporter_id, target, ",".join(formats))
    render_result = exporter.export(
        ExportRequest(
            publication=publication, panel_images=panel_images, output_dir=work_dir / "rendered",
            formats=formats, target=target, timeout_seconds=timeout_seconds,
        )
    )
    export_id = f"exp_{uuid.uuid4().hex[:12]}"
    artifacts = _upload_rendered_artifacts(
        storage, exports_bucket=exports_bucket, message=message,
        export_id=export_id, files=render_result.files,
    )
    doc = _build_export_document(
        message, export_id=export_id, publication=publication, publication_key=publication_key,
        exporter_id=render_result.exporter_id, target=target, artifacts=artifacts,
    )
    return _finalize_export(
        message, storage=storage, story_bucket=story_bucket,
        doc=doc, cache_key=cache_key, work_dir=work_dir,
    )


def run_export_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    exporter: PublicationExporterPort,
    story_bucket: str,
    panel_bucket: str,
    exports_bucket: str,
    default_formats: tuple[ExportFormat, ...] = DEFAULT_EXPORT_FORMATS,
    default_target: ExportTarget = DEFAULT_EXPORT_TARGET,
    timeout_seconds: float = float(DEFAULT_EXPORTER_TIMEOUT_S),
) -> ExportStageResult:
    """Download Stage 9 PublicationDocument + panel JPEGs and render PDF/PNG/ZIP exports."""
    pub_key = require_artifact_key(message, "publication_key", "publications")
    formats = _resolve_formats(message, default_formats)
    target = _resolve_target(message, default_target)
    with tempfile.TemporaryDirectory(prefix="cxl_export_") as tmp:
        return _export_in_workdir(
            message,
            storage=storage,
            exporter=exporter,
            buckets=(story_bucket, panel_bucket, exports_bucket),
            publication_key=pub_key,
            formats=formats,
            target=target,
            timeout_seconds=timeout_seconds,
            work_dir=Path(tmp),
        )
