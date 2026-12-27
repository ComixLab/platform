"""Stage 7 PagePlanDocument v1.0 domain models (panel selection, bubbles, and layouts)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

BubbleKind = Literal["speech", "thought", "shout", "whisper", "caption", "sfx"]
BubbleAnchor = Literal[
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "top_center",
    "bottom_center",
]
ReadingDirection = Literal["ltr", "rtl"]

# Planning policy limits: single source for adapter defaults and worker-settings bounds.
DEFAULT_MAX_PANELS_PER_PAGE = 6
MAX_PANELS_PER_PAGE_LIMIT = 9
DEFAULT_MAX_BUBBLE_CHARS = 120
MIN_BUBBLE_CHARS = 20
MAX_BUBBLE_CHARS_LIMIT = 500


@dataclass(frozen=True)
class NormalizedRect:
    """Axis-aligned rectangle in normalized [0.0, 1.0] page or frame coordinates."""

    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class PlannedBubble:
    """One condensed dialogue or caption bubble anchored to avoid detected faces."""

    id: str
    beat_id: str
    speaker: str | None
    kind: BubbleKind
    text: str
    original_text: str
    language: str
    anchor: BubbleAnchor
    box: NormalizedRect


@dataclass(frozen=True)
class PlannedPanel:
    """One comic panel referencing a candidate frame, smart-crop box, and bubbles."""

    id: str
    scene_id: str
    beat_ids: tuple[str, ...]
    frame_id: str | None
    frame_object_key: str | None
    alternate_frame_ids: tuple[str, ...]
    reading_order: int
    box: NormalizedRect
    crop_box: NormalizedRect
    bubbles: tuple[PlannedBubble, ...] = ()


@dataclass(frozen=True)
class PlannedPage:
    """One printable comic page with a named layout template and ordered panels."""

    page_number: int
    layout_id: str
    panels: tuple[PlannedPanel, ...] = ()


@dataclass(frozen=True)
class PagePlanDocument:
    """Versioned Stage 7 page plan shared by printable page and vertical scroll composers."""

    job_id: str
    workspace_id: str
    project_id: str
    story_key: str
    analysis_key: str
    planner_id: str
    pages: tuple[PlannedPage, ...] = ()
    target_pages: int | None = None
    reading_direction: ReadingDirection = "ltr"
    schema_version: Literal["1.0"] = "1.0"


@dataclass(frozen=True)
class PagePlanResult:
    """Output returned by a PagePlannerPort adapter."""

    planner_id: str
    document: PagePlanDocument


def _rect_to_dict(rect: NormalizedRect) -> dict[str, float]:
    return {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h}


def _bubble_to_dict(bubble: PlannedBubble) -> dict[str, Any]:
    return {
        "id": bubble.id,
        "beat_id": bubble.beat_id,
        "speaker": bubble.speaker,
        "kind": bubble.kind,
        "text": bubble.text,
        "original_text": bubble.original_text,
        "language": bubble.language,
        "anchor": bubble.anchor,
        "box": _rect_to_dict(bubble.box),
    }


def _panel_to_dict(panel: PlannedPanel) -> dict[str, Any]:
    return {
        "id": panel.id,
        "scene_id": panel.scene_id,
        "beat_ids": list(panel.beat_ids),
        "frame_id": panel.frame_id,
        "frame_object_key": panel.frame_object_key,
        "alternate_frame_ids": list(panel.alternate_frame_ids),
        "reading_order": panel.reading_order,
        "box": _rect_to_dict(panel.box),
        "crop_box": _rect_to_dict(panel.crop_box),
        "bubbles": [_bubble_to_dict(b) for b in panel.bubbles],
    }


def _page_to_dict(page: PlannedPage) -> dict[str, Any]:
    return {
        "page_number": page.page_number,
        "layout_id": page.layout_id,
        "panels": [_panel_to_dict(p) for p in page.panels],
    }


def page_plan_to_dict(doc: PagePlanDocument) -> dict[str, Any]:
    """Serialize PagePlanDocument strictly conforming to page_plan.v1.json."""
    return {
        "schema_version": doc.schema_version,
        "job_id": doc.job_id,
        "workspace_id": doc.workspace_id,
        "project_id": doc.project_id,
        "story_key": doc.story_key,
        "analysis_key": doc.analysis_key,
        "planner_id": doc.planner_id,
        "reading_direction": doc.reading_direction,
        "target_pages": doc.target_pages,
        "pages": [_page_to_dict(page) for page in doc.pages],
    }
