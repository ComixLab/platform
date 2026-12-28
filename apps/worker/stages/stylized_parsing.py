"""Strict JSON parser for Stage 8 StylizedPanelsDocument v1.0 consumed by Stage 9."""

from __future__ import annotations

from typing import Any

from apps.worker.stages.plan_parsing import _parse_rect
from packages.core.domain import (
    VALID_STYLE_PRESETS,
    StylePreset,
    StylizedPanel,
    StylizedPanelsDocument,
)
from packages.core.errors import PermanentStageError


def _require_str(mapping: dict[str, Any], field: str) -> str:
    value = mapping.get(field)
    if not isinstance(value, str) or not value:
        raise PermanentStageError(f"Stylized manifest missing valid {field}")
    return value


def _require_pos_int(mapping: dict[str, Any], field: str) -> int:
    value = mapping.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise PermanentStageError(f"Stylized manifest has invalid {field}")
    return value


def _require_preset(mapping: dict[str, Any], field: str) -> StylePreset:
    value = mapping.get(field)
    if value == "comic_ink":
        return "comic_ink"
    if value == "halftone_pop":
        return "halftone_pop"
    if value == "clean":
        return "clean"
    raise PermanentStageError(
        f"Stylized manifest has unsupported {field}: {value!r} "
        f"(valid: {sorted(VALID_STYLE_PRESETS)})"
    )


def _optional_str(mapping: dict[str, Any], field: str) -> str | None:
    value = mapping.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise PermanentStageError(f"Stylized manifest has non-string {field}")
    return value


def _parse_stylized_panel(raw: Any) -> StylizedPanel:
    if not isinstance(raw, dict):
        raise PermanentStageError("Stylized panel entry must be a JSON object")
    is_placeholder = raw.get("is_placeholder")
    if not isinstance(is_placeholder, bool):
        raise PermanentStageError("Stylized panel missing boolean is_placeholder")
    return StylizedPanel(
        panel_id=_require_str(raw, "panel_id"),
        page_number=_require_pos_int(raw, "page_number"),
        reading_order=_require_pos_int(raw, "reading_order"),
        source_frame_id=_optional_str(raw, "source_frame_id"),
        source_frame_key=_optional_str(raw, "source_frame_key"),
        object_key=_require_str(raw, "object_key"),
        content_type=_require_str(raw, "content_type"),
        width=_require_pos_int(raw, "width"),
        height=_require_pos_int(raw, "height"),
        size_bytes=_require_pos_int(raw, "size_bytes"),
        crop_box=_parse_rect(raw.get("crop_box"), "crop_box"),
        style_preset=_require_preset(raw, "style_preset"),
        is_placeholder=is_placeholder,
    )


def parse_stylized_panels(raw: object) -> StylizedPanelsDocument:
    """Parse and validate a StylizedPanelsDocument v1.0 JSON payload."""
    if not isinstance(raw, dict):
        raise PermanentStageError("Stylized panels document must be a JSON object")
    if raw.get("schema_version") != "1.0":
        version = raw.get("schema_version")
        raise PermanentStageError(f"Unsupported stylized schema_version: {version}")
    raw_panels = raw.get("panels")
    if not isinstance(raw_panels, list):
        raise PermanentStageError("Stylized panels document missing panels list")
    return StylizedPanelsDocument(
        schema_version="1.0",
        job_id=_require_str(raw, "job_id"),
        workspace_id=_require_str(raw, "workspace_id"),
        project_id=_require_str(raw, "project_id"),
        page_plan_key=_require_str(raw, "page_plan_key"),
        cache_key=_require_str(raw, "cache_key"),
        stylizer_id=_require_str(raw, "stylizer_id"),
        style_preset=_require_preset(raw, "style_preset"),
        panels=tuple(_parse_stylized_panel(item) for item in raw_panels),
    )
