"""Stage 9 (comixlab.render.compose) handler: compose editable PublicationDocument v1.0."""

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
from apps.worker.stages.plan_parsing import parse_page_plan
from apps.worker.stages.stylized_parsing import parse_stylized_panels
from packages.core.domain import (
    DEFAULT_COMPOSER_DPI,
    DEFAULT_PAGE_FORMAT,
    VALID_PAGE_FORMATS,
    ComposeRequest,
    PageFormatPreset,
    PagePlanDocument,
    PublicationDocument,
    StageMessage,
    StylizedPanelsDocument,
    is_tenant_job_artifact_key,
    publication_to_dict,
)
from packages.core.errors import PermanentStageError, PublicationCompositionError
from packages.core.ports import PublicationComposerPort, StoragePort


@dataclasses.dataclass(frozen=True)
class ComposeStageResult:
    """Summary returned by ``run_compose_stage`` for checkpointing and structured logs."""

    publication_id: str
    publication_key: str
    cache_key: str
    composer_id: str
    page_format: PageFormatPreset
    page_count: int
    panel_count: int
    bubble_count: int


def _resolve_page_format(
    message: StageMessage, default_format: PageFormatPreset
) -> PageFormatPreset:
    raw = payload_str(message, "page_format")
    if not raw:
        return default_format
    if raw not in VALID_PAGE_FORMATS:
        raise PermanentStageError(f"Unsupported page_format: {raw!r}")
    return cast(PageFormatPreset, raw)


def _validate_tenant_ownership(
    message: StageMessage, page_plan: PagePlanDocument, stylized: StylizedPanelsDocument
) -> None:
    expected = (message.workspace_id, message.project_id, message.job_id)
    if (page_plan.workspace_id, page_plan.project_id, page_plan.job_id) != expected:
        raise PermanentStageError("PagePlanDocument tenant/job mismatch")
    if (stylized.workspace_id, stylized.project_id, stylized.job_id) != expected:
        raise PermanentStageError("StylizedPanelsDocument tenant/job mismatch")
    for panel in stylized.panels:
        if not is_tenant_job_artifact_key(
            message.workspace_id, message.project_id, message.job_id, "panels", panel.object_key
        ):
            raise PermanentStageError(f"Invalid stylized panel object_key: {panel.object_key!r}")


def _publication_object_key(workspace_id: str, project_id: str, job_id: str) -> str:
    token = uuid.uuid4().hex[:12]
    return f"{workspace_id}/{project_id}/publications/{job_id}/publication.{token}.v1.json"


def _load_inputs(
    storage: StoragePort,
    *,
    story_bucket: str,
    page_plan_key: str,
    stylized_key: str,
    work_dir: Path,
) -> tuple[Path, Path, PagePlanDocument, StylizedPanelsDocument]:
    plan_path = work_dir / "page_plan.v1.json"
    stylized_path = work_dir / "stylized.v1.json"
    plan_raw = download_json_object(storage, bucket=story_bucket, key=page_plan_key, dest=plan_path)
    stylized_raw = download_json_object(
        storage, bucket=story_bucket, key=stylized_key, dest=stylized_path
    )
    return plan_path, stylized_path, parse_page_plan(plan_raw), parse_stylized_panels(stylized_raw)


def _compose_document(
    composer: PublicationComposerPort, request: ComposeRequest
) -> tuple[PublicationDocument, str]:
    try:
        composed = composer.compose(request)
    except PublicationCompositionError as exc:
        raise PermanentStageError(str(exc)) from exc
    return composed.document, composed.composer_id


def _build_stage_result(
    doc: PublicationDocument, *, pub_key: str, cache_key: str, composer_id: str
) -> ComposeStageResult:
    panel_count = sum(len(page.panels) for page in doc.pages)
    bubble_count = sum(len(panel.bubbles) for page in doc.pages for panel in page.panels)
    return ComposeStageResult(
        publication_id=doc.publication_id,
        publication_key=pub_key,
        cache_key=cache_key,
        composer_id=composer_id,
        page_format=doc.page_spec.format_preset,
        page_count=len(doc.pages),
        panel_count=panel_count,
        bubble_count=bubble_count,
    )


def _build_request(
    message: StageMessage,
    *,
    keys: tuple[str, str],
    cache_key: str,
    panel_bucket: str,
    docs: tuple[PagePlanDocument, StylizedPanelsDocument],
    page_format: PageFormatPreset,
    default_dpi: int,
) -> ComposeRequest:
    plan_key, stylized_key = keys
    page_plan, stylized = docs
    return ComposeRequest(
        job_id=message.job_id,
        workspace_id=message.workspace_id,
        project_id=message.project_id,
        page_plan_key=plan_key,
        stylized_key=stylized_key,
        cache_key=cache_key,
        panel_bucket=panel_bucket,
        page_plan=page_plan,
        stylized=stylized,
        page_format=page_format,
        dpi=default_dpi,
    )


def _compose_in_workdir(
    message: StageMessage,
    *,
    storage: StoragePort,
    composer: PublicationComposerPort,
    buckets: tuple[str, str],
    keys: tuple[str, str],
    page_format: PageFormatPreset,
    default_dpi: int,
    work_dir: Path,
) -> ComposeStageResult:
    story_bucket, panel_bucket = buckets
    plan_key, stylized_key = keys
    plan_path, styl_path, page_plan, stylized = _load_inputs(
        storage,
        story_bucket=story_bucket,
        page_plan_key=plan_key,
        stylized_key=stylized_key,
        work_dir=work_dir,
    )
    _validate_tenant_ownership(message, page_plan, stylized)
    cache_key = sha256_files(
        (plan_path, styl_path), "compose", composer.composer_id, page_format, str(default_dpi)
    )
    request = _build_request(
        message,
        keys=keys,
        cache_key=cache_key,
        panel_bucket=panel_bucket,
        docs=(page_plan, stylized),
        page_format=page_format,
        default_dpi=default_dpi,
    )
    doc, composer_id = _compose_document(composer, request)
    pub_key = _publication_object_key(message.workspace_id, message.project_id, message.job_id)
    upload_json_document(
        storage,
        bucket=story_bucket,
        object_key=pub_key,
        document=publication_to_dict(doc),
        work_dir=work_dir,
    )
    return _build_stage_result(doc, pub_key=pub_key, cache_key=cache_key, composer_id=composer_id)


def run_compose_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    composer: PublicationComposerPort,
    story_bucket: str,
    panel_bucket: str,
    default_page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT,
    default_dpi: int = DEFAULT_COMPOSER_DPI,
) -> ComposeStageResult:
    """Download Stage 7 page plan + Stage 8 stylized manifest, compose PublicationDocument v1.0."""
    plan_key = require_artifact_key(message, "page_plan_key", "page-plans")
    stylized_key = require_artifact_key(message, "stylized_key", "stylized")
    page_format = _resolve_page_format(message, default_page_format)
    with tempfile.TemporaryDirectory(prefix="cxl_compose_") as tmp:
        return _compose_in_workdir(
            message,
            storage=storage,
            composer=composer,
            buckets=(story_bucket, panel_bucket),
            keys=(plan_key, stylized_key),
            page_format=page_format,
            default_dpi=default_dpi,
            work_dir=Path(tmp),
        )
