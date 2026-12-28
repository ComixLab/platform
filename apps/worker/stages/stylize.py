"""Stage 8 (comixlab.media.stylize): smart-crop and apply comic filters to planned panels."""

from __future__ import annotations

import dataclasses
import hashlib
import secrets
import tempfile
import time
from pathlib import Path

from apps.worker.stages.common import (
    download_json_object,
    require_artifact_key,
    upload_json_document,
)
from apps.worker.stages.plan_parsing import parse_page_plan
from packages.core.domain import (
    VALID_STYLE_PRESETS,
    PagePlanDocument,
    PlannedPanel,
    StageMessage,
    StylePreset,
    StylizedPanel,
    StylizedPanelsDocument,
    is_tenant_working_frame_key,
    stylized_panels_to_dict,
)
from packages.core.errors import (
    PanelStylizationError,
    PermanentStageError,
    StorageObjectNotFoundError,
)
from packages.core.ports import PanelStylizerPort, StoragePort


@dataclasses.dataclass(frozen=True)
class StylizeStageResult:
    """Summary returned by run_stylize_stage for job checkpointing and logging."""

    stylized_key: str
    cache_key: str
    stylizer_id: str
    style_preset: StylePreset
    panel_count: int
    placeholder_count: int
    total_bytes: int


@dataclasses.dataclass(frozen=True)
class _StylizeContext:
    message: StageMessage
    storage: StoragePort
    stylizer: PanelStylizerPort
    working_bucket: str
    panel_bucket: str
    style_preset: StylePreset
    max_dimension: int
    tmp_path: Path
    attempt_token: str
    deadline: float | None


def _check_stage_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise PanelStylizationError("stylize stage exceeded the configured time budget")


def _remaining_budget(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PanelStylizationError("stylize stage exceeded the configured time budget")
    return remaining


def _resolve_style_preset(message: StageMessage, default_style: StylePreset) -> StylePreset:
    raw = message.payload.get("style_preset")
    candidate: object = default_style if raw is None else raw
    if not isinstance(candidate, str) or candidate not in VALID_STYLE_PRESETS:
        raise PermanentStageError(f"Invalid style_preset: {candidate!r}")
    return candidate


def _compute_cache_key(
    page_plan_key: str, stylizer_id: str, style_preset: StylePreset, max_dimension: int
) -> str:
    digest = hashlib.sha256(
        f"{page_plan_key}|{stylizer_id}|{style_preset}|{max_dimension}".encode()
    ).hexdigest()
    return f"stylize-{digest[:16]}"


def _download_panel_frame(ctx: _StylizeContext, panel: PlannedPanel) -> Path | None:
    if panel.frame_object_key is None:
        return None
    msg = ctx.message
    if not is_tenant_working_frame_key(
        msg.workspace_id, msg.project_id, msg.job_id, panel.frame_object_key
    ):
        raise PermanentStageError(
            f"Invalid frame_object_key for panel {panel.id}: {panel.frame_object_key}"
        )
    src_path = ctx.tmp_path / f"src_{panel.id}.jpg"
    try:
        ctx.storage.download_file(
            bucket=ctx.working_bucket, object_key=panel.frame_object_key, dest_path=src_path
        )
    except StorageObjectNotFoundError as exc:
        raise PermanentStageError(
            f"Missing source frame artifact for panel {panel.id}: {panel.frame_object_key}"
        ) from exc
    return src_path


def _stylize_one_panel(
    ctx: _StylizeContext, page_number: int, panel: PlannedPanel
) -> StylizedPanel:
    _check_stage_deadline(ctx.deadline)
    src_path = _download_panel_frame(ctx, panel)
    remaining = _remaining_budget(ctx.deadline)
    dest_path = ctx.tmp_path / f"out_{panel.id}.jpg"
    asset = ctx.stylizer.stylize_panel(
        panel_id=panel.id,
        src_path=src_path,
        dest_path=dest_path,
        crop_box=panel.crop_box,
        style_preset=ctx.style_preset,
        max_dimension=ctx.max_dimension,
        timeout_seconds=remaining,
    )
    _check_stage_deadline(ctx.deadline)
    msg = ctx.message
    panel_key = (
        f"{msg.workspace_id}/{msg.project_id}/panels/{msg.job_id}/"
        f"{panel.id}.{ctx.attempt_token}.jpg"
    )
    ctx.storage.upload_file(
        bucket=ctx.panel_bucket,
        object_key=panel_key,
        src_path=asset.local_path,
        content_type=asset.content_type,
    )
    _check_stage_deadline(ctx.deadline)
    return StylizedPanel(
        panel_id=panel.id, page_number=page_number, reading_order=panel.reading_order,
        source_frame_id=panel.frame_id, source_frame_key=panel.frame_object_key,
        object_key=panel_key, content_type=asset.content_type,
        width=asset.width, height=asset.height, size_bytes=asset.size_bytes,
        crop_box=panel.crop_box, style_preset=asset.style_preset,
        is_placeholder=asset.is_placeholder,
    )


def _build_document(
    ctx: _StylizeContext,
    plan: PagePlanDocument,
    *,
    page_plan_key: str,
    cache_key: str,
) -> StylizedPanelsDocument:
    panels = tuple(
        _stylize_one_panel(ctx, page.page_number, panel)
        for page in plan.pages
        for panel in page.panels
    )
    return StylizedPanelsDocument(
        schema_version="1.0",
        job_id=ctx.message.job_id,
        workspace_id=ctx.message.workspace_id,
        project_id=ctx.message.project_id,
        page_plan_key=page_plan_key,
        cache_key=cache_key,
        stylizer_id=f"{ctx.stylizer.stylizer_id}:{ctx.style_preset}",
        style_preset=ctx.style_preset,
        panels=panels,
    )


def _build_result(
    doc: StylizedPanelsDocument, *, stylized_key: str, cache_key: str
) -> StylizeStageResult:
    return StylizeStageResult(
        stylized_key=stylized_key,
        cache_key=cache_key,
        stylizer_id=doc.stylizer_id,
        style_preset=doc.style_preset,
        panel_count=len(doc.panels),
        placeholder_count=sum(1 for p in doc.panels if p.is_placeholder),
        total_bytes=sum(p.size_bytes for p in doc.panels),
    )


def run_stylize_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    stylizer: PanelStylizerPort,
    working_bucket: str,
    story_bucket: str,
    panel_bucket: str,
    default_style: StylePreset = "comic_ink",
    max_dimension: int = 1600,
    timeout_seconds: float | None = None,
) -> StylizeStageResult:
    """Download Stage 7 PagePlanDocument, stylize each panel, and upload manifest + images."""
    page_plan_key = require_artifact_key(message, "page_plan_key", "page-plans")
    style_preset = _resolve_style_preset(message, default_style)
    attempt_token = secrets.token_hex(6)
    cache_key = _compute_cache_key(page_plan_key, stylizer.stylizer_id, style_preset, max_dimension)
    deadline = None if timeout_seconds is None else time.monotonic() + timeout_seconds
    with tempfile.TemporaryDirectory(prefix="cxl_stylize_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        raw_plan = download_json_object(
            storage, bucket=story_bucket, key=page_plan_key, dest=tmp_path / "page_plan.json"
        )
        plan = parse_page_plan(raw_plan)
        ctx = _StylizeContext(
            message, storage, stylizer, working_bucket, panel_bucket,
            style_preset, max_dimension, tmp_path, attempt_token, deadline,
        )
        doc = _build_document(ctx, plan, page_plan_key=page_plan_key, cache_key=cache_key)
        _check_stage_deadline(deadline)
        stylized_key = (
            f"{doc.workspace_id}/{doc.project_id}/stylized/{doc.job_id}/"
            f"stylized.{attempt_token}.v1.json"
        )
        upload_json_document(
            storage, bucket=story_bucket, object_key=stylized_key,
            document=stylized_panels_to_dict(doc), work_dir=tmp_path,
        )
        _check_stage_deadline(deadline)
        return _build_result(doc, stylized_key=stylized_key, cache_key=cache_key)
