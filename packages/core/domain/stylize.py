"""Stage 8 domain models: StylizedPanelsDocument v1.0 and panel asset records."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from packages.core.domain.page_plan import NormalizedRect

StylePreset = Literal["comic_ink", "halftone_pop", "clean"]

VALID_STYLE_PRESETS: tuple[StylePreset, ...] = ("comic_ink", "halftone_pop", "clean")


@dataclass(frozen=True)
class StylizedPanelAsset:
    """Local stylized panel image produced by a PanelStylizerPort adapter."""

    panel_id: str
    local_path: Path
    content_type: str
    width: int
    height: int
    size_bytes: int
    style_preset: StylePreset
    is_placeholder: bool = False


@dataclass(frozen=True)
class StylizedPanel:
    """Persisted stylized panel asset entry inside StylizedPanelsDocument."""

    panel_id: str
    page_number: int
    reading_order: int
    source_frame_id: str | None
    source_frame_key: str | None
    object_key: str
    content_type: str
    width: int
    height: int
    size_bytes: int
    crop_box: NormalizedRect
    style_preset: StylePreset
    is_placeholder: bool = False


@dataclass(frozen=True)
class StylizedPanelsDocument:
    """Stage 8 manifest artifact stored as stylized.<token>.v1.json."""

    schema_version: str
    job_id: str
    workspace_id: str
    project_id: str
    page_plan_key: str
    cache_key: str
    stylizer_id: str
    style_preset: StylePreset
    panels: tuple[StylizedPanel, ...]


def _rect_to_dict(rect: NormalizedRect) -> dict[str, float]:
    return {
        "x": round(rect.x, 4),
        "y": round(rect.y, 4),
        "w": round(rect.w, 4),
        "h": round(rect.h, 4),
    }


def _panel_to_dict(panel: StylizedPanel) -> dict[str, Any]:
    return {
        "panel_id": panel.panel_id,
        "page_number": panel.page_number,
        "reading_order": panel.reading_order,
        "source_frame_id": panel.source_frame_id,
        "source_frame_key": panel.source_frame_key,
        "object_key": panel.object_key,
        "content_type": panel.content_type,
        "width": panel.width,
        "height": panel.height,
        "size_bytes": panel.size_bytes,
        "crop_box": _rect_to_dict(panel.crop_box),
        "style_preset": panel.style_preset,
        "is_placeholder": panel.is_placeholder,
    }


def stylized_panels_to_dict(doc: StylizedPanelsDocument) -> dict[str, Any]:
    """Serialize StylizedPanelsDocument to a JSON dict matching stylized_panels.v1.json."""
    return {
        "schema_version": doc.schema_version,
        "job_id": doc.job_id,
        "workspace_id": doc.workspace_id,
        "project_id": doc.project_id,
        "page_plan_key": doc.page_plan_key,
        "cache_key": doc.cache_key,
        "stylizer_id": doc.stylizer_id,
        "style_preset": doc.style_preset,
        "panels": [_panel_to_dict(p) for p in doc.panels],
    }
  
