"""Stage 8 (comixlab.media.stylize): smart-crop and apply comic filters to planned panels."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import secrets
import tempfile
from pathlib import Path

from apps.worker.stages.common import payload_str
from apps.worker.stages.plan_parsing import parse_page_plan
from packages.core.domain import (
    VALID_STYLE_PRESETS,
    PagePlanDocument,
    PlannedPanel,
    StageMessage,
    StylePreset,
    StylizedPanel,
    StylizedPanelsDocument,
    is_tenant_job_artifact_key,
    is_tenant_working_frame_key,
    stylized_panels_to_dict,
)
from packages.core.errors import PermanentStageError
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


def _resolve_style_preset(message: StageMessage, default_style: StylePreset) -> StylePreset:
    raw = message.payload.get("style_preset")
    candidate: object = default_style if raw is None else raw
    if not isinstance(candidate, str) or candidate not in VALID_STYLE_PRESETS:
        raise PermanentStageError(f"Invalid style_preset: {candidate!r}")
    return candidate


def _download_page_plan(
    storage: StoragePort, *, bucket: str, key: str, dest: Path
) -> PagePlanDocument:
    storage.download_file(bucket=bucket, object_key=key, dest_path=dest)
    try:
        raw = json.loads(dest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PermanentStageError(f"Corrupt page plan JSON: {exc}") from exc
    return parse_page_plan(raw)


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
    ctx.storage.download_file(
        bucket=ctx.working_bucket, object_key=panel.frame_object_key, dest_path=src_path
    )
    return src_path


def _stylize_one_panel(
    ctx: _StylizeContext, page_number: int, panel: PlannedPanel
) -> StylizedPanel:
    src_path = _download_panel_frame(ctx, panel)
    dest_path = ctx.tmp_path / f"out_{panel.id}.jpg"
    asset = ctx.stylizer.stylize_panel(
        panel_id=panel.id,
        src_path=src_path,
        dest_path=dest_path,
        crop_box=panel.crop_box,
        style_preset=ctx.style_preset,
        max_dimension=ctx.max_dimension,
    )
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
    return StylizedPanel(
        panel_id=panel.id,
        page_number=page_number,
        reading_order=panel.reading_order,
        source_frame_id=panel.frame_id,
        source_frame_key=panel.frame_object_key,
        object_key=panel_key,
        content_type=asset.content_type,
        width=asset.width,
        height=asset.height,
        size_bytes=asset.size_bytes,
        crop_box=panel.crop_box,
        style_preset=asset.style_preset,
        is_placeholder=asset.is_placeholder,
    )


def _upload_manifest(
    storage: StoragePort,
    *,
    bucket: str,
    tmp_path: Path,
    attempt_token: str,
    doc: StylizedPanelsDocument,
) -> str:
    stylized_key = (
        f"{doc.workspace_id}/{doc.project_id}/stylized/{doc.job_id}/"
        f"stylized.{attempt_token}.v1.json"
    )
    manifest_path = tmp_path / "stylized.v1.json"
    manifest_path.write_text(
        json.dumps(stylized_panels_to_dict(doc), ensure_ascii=False), encoding="utf-8"
    )
    storage.upload_file(
        bucket=bucket,
        object_key=stylized_key,
        src_path=manifest_path,
        content_type="application/json",
    )
    return stylized_key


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


def _require_page_plan_key(message: StageMessage) -> str:
    page_plan_key = payload_str(message, "page_plan_key")
    if not page_plan_key or not is_tenant_job_artifact_key(
        message.workspace_id, message.project_id, message.job_id, "page-plans", page_plan_key
    ):
        raise PermanentStageError("Invalid or missing page_plan_key in stylize payload")
    return page_plan_key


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
) -> StylizeStageResult:
    """Download Stage 7 PagePlanDocument, stylize each panel, and upload manifest + images."""
    page_plan_key = _require_page_plan_key(message)
    style_preset = _resolve_style_preset(message, default_style)
    attempt_token = secrets.token_hex(6)
    cache_key = _compute_cache_key(page_plan_key, stylizer.stylizer_id, style_preset, max_dimension)
    with tempfile.TemporaryDirectory(prefix="cxl_stylize_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        plan = _download_page_plan(
            storage, bucket=story_bucket, key=page_plan_key, dest=tmp_path / "page_plan.json"
        )
        ctx = _StylizeContext(
            message, storage, stylizer, working_bucket, panel_bucket,
            style_preset, max_dimension, tmp_path, attempt_token,
        )
        doc = _build_document(ctx, plan, page_plan_key=page_plan_key, cache_key=cache_key)
        stylized_key = _upload_manifest(
            storage, bucket=story_bucket, tmp_path=tmp_path, attempt_token=attempt_token, doc=doc
        )
    return StylizeStageResult(
        stylized_key=stylized_key, cache_key=cache_key, stylizer_id=doc.stylizer_id,
        style_preset=style_preset, panel_count=len(doc.panels),
        placeholder_count=sum(1 for p in doc.panels if p.is_placeholder),
        total_bytes=sum(p.size_bytes for p in doc.panels),
    )
