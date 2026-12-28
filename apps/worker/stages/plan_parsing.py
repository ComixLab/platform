"""Strict parser for Stage 7 PagePlanDocument v1.0 JSON artifacts."""

from __future__ import annotations

from typing import Any, cast

from packages.core.domain import (
    BubbleAnchor,
    BubbleKind,
    NormalizedRect,
    PagePlanDocument,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    ReadingDirection,
)
from packages.core.errors import PermanentStageError

_VALID_ANCHORS = frozenset({
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
    "top_center",
    "bottom_center",
})
_VALID_BUBBLE_KINDS = frozenset({"speech", "thought", "shout", "whisper", "caption", "sfx"})
_VALID_DIRECTIONS = frozenset({"ltr", "rtl"})


def _parse_rect(raw: Any, label: str) -> NormalizedRect:
    if not isinstance(raw, dict):
        raise PermanentStageError(f"Corrupt page plan: invalid {label}")
    try:
        x, y, w, h = float(raw["x"]), float(raw["y"]), float(raw["w"]), float(raw["h"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Corrupt page plan: malformed {label}") from exc
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and 0.0 <= w <= 1.0 and 0.0 <= h <= 1.0):
        raise PermanentStageError(f"Corrupt page plan: {label} out of [0, 1] range")
    return NormalizedRect(x=x, y=y, w=w, h=h)


def _parse_bubble(raw: Any) -> PlannedBubble:
    if not isinstance(raw, dict):
        raise PermanentStageError("Corrupt page plan: bubble entry is not an object")
    kind = raw.get("kind")
    anchor = raw.get("anchor")
    if (
        not isinstance(kind, str)
        or kind not in _VALID_BUBBLE_KINDS
        or not isinstance(anchor, str)
        or anchor not in _VALID_ANCHORS
    ):
        raise PermanentStageError("Corrupt page plan: invalid bubble kind or anchor")
    try:
        return PlannedBubble(
            id=str(raw["id"]),
            beat_id=str(raw["beat_id"]),
            speaker=None if raw.get("speaker") is None else str(raw["speaker"]),
            kind=cast(BubbleKind, kind),
            text=str(raw["text"]),
            original_text=str(raw["original_text"]),
            language=str(raw["language"]),
            anchor=cast(BubbleAnchor, anchor),
            box=_parse_rect(raw.get("box"), "bubble.box"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Corrupt page plan bubble: {exc}") from exc


def _parse_panel(raw: Any) -> PlannedPanel:
    if not isinstance(raw, dict):
        raise PermanentStageError("Corrupt page plan: panel entry is not an object")
    beat_ids_raw = raw.get("beat_ids")
    alt_raw = raw.get("alternate_frame_ids")
    bubbles_raw = raw.get("bubbles")
    if (
        not isinstance(beat_ids_raw, list)
        or not isinstance(alt_raw, list)
        or not isinstance(bubbles_raw, list)
    ):
        raise PermanentStageError("Corrupt page plan: invalid panel lists")
    try:
        panel_id = str(raw["id"])
        scene_id = str(raw["scene_id"])
        reading_order = int(raw["reading_order"])
        frame_id = None if raw.get("frame_id") is None else str(raw["frame_id"])
        frame_key = None if raw.get("frame_object_key") is None else str(raw["frame_object_key"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Corrupt page plan panel: {exc}") from exc
    if not panel_id or not scene_id or reading_order < 1:
        raise PermanentStageError("Corrupt page plan: invalid panel id, scene_id, or reading_order")
    return PlannedPanel(
        id=panel_id,
        scene_id=scene_id,
        beat_ids=tuple(str(b) for b in beat_ids_raw),
        frame_id=frame_id,
        frame_object_key=frame_key,
        alternate_frame_ids=tuple(str(fid) for fid in alt_raw),
        reading_order=reading_order,
        box=_parse_rect(raw.get("box"), "panel.box"),
        crop_box=_parse_rect(raw.get("crop_box"), "panel.crop_box"),
        bubbles=tuple(_parse_bubble(b) for b in bubbles_raw),
    )


def _parse_page(raw: Any) -> PlannedPage:
    if not isinstance(raw, dict) or not isinstance(raw.get("panels"), list):
        raise PermanentStageError("Corrupt page plan: invalid page entry")
    try:
        page_number = int(raw["page_number"])
        layout_id = str(raw["layout_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Corrupt page plan page: {exc}") from exc
    if page_number < 1 or not layout_id:
        raise PermanentStageError("Corrupt page plan: invalid page_number or layout_id")
    return PlannedPage(
        page_number=page_number,
        layout_id=layout_id,
        panels=tuple(_parse_panel(p) for p in raw["panels"]),
    )


def parse_page_plan(raw: object) -> PagePlanDocument:
    """Parse and validate a PagePlanDocument v1.0 JSON payload."""
    if not isinstance(raw, dict) or not isinstance(raw.get("pages"), list):
        raise PermanentStageError("Corrupt page plan: root must be an object with pages")
    if raw.get("schema_version") != "1.0":
        raise PermanentStageError("Corrupt page plan: unsupported schema_version")
    direction = raw.get("reading_direction")
    if not isinstance(direction, str) or direction not in _VALID_DIRECTIONS:
        raise PermanentStageError("Corrupt page plan: invalid reading_direction")
    raw_tp = raw.get("target_pages")
    target_pages: int | None = None
    if raw_tp is not None:
        if isinstance(raw_tp, bool) or not isinstance(raw_tp, int) or raw_tp < 1:
            raise PermanentStageError("Corrupt page plan: invalid target_pages")
        target_pages = raw_tp
    try:
        return PagePlanDocument(
            schema_version="1.0",
            job_id=str(raw["job_id"]),
            workspace_id=str(raw["workspace_id"]),
            project_id=str(raw["project_id"]),
            story_key=str(raw["story_key"]),
            analysis_key=str(raw["analysis_key"]),
            planner_id=str(raw["planner_id"]),
            reading_direction=cast(ReadingDirection, direction),
            target_pages=target_pages,
            pages=tuple(_parse_page(p) for p in raw["pages"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentStageError(f"Corrupt page plan document: {exc}") from exc
