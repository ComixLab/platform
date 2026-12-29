"""Strict JSON parser for Stage 9 PublicationDocument v1.0 consumed by Stage 10."""

from __future__ import annotations

from typing import Any, cast, get_args

from packages.core.domain import (
    VALID_PAGE_FORMATS,
    BubbleAnchor,
    BubbleKind,
    BubbleTailDirection,
    NormalizedRect,
    PageFormatPreset,
    PageSpec,
    PixelRect,
    PublicationBubble,
    PublicationDocument,
    PublicationPage,
    PublicationPanel,
    ReadingDirection,
    StylePreset,
    TextScript,
    TypographySpec,
)
from packages.core.errors import PermanentStageError

# Derived from the domain type so the parser cannot drift from the PublicationDocument contract.
_VALID_BUBBLE_KINDS = frozenset(get_args(BubbleKind))
_VALID_ANCHORS = frozenset(
    {"top_left", "top_right", "bottom_left", "bottom_right", "top_center", "bottom_center"}
)
_VALID_SCRIPTS = frozenset({"latin", "devanagari", "mixed"})
_VALID_TAILS = frozenset({"none", "bottom_left", "bottom_right", "top_left", "top_right"})
_VALID_STYLES = frozenset({"comic_ink", "halftone_pop", "clean"})
_VALID_DIRECTIONS = frozenset({"ltr", "rtl"})
_MIN_DPI = 72
_MAX_DPI = 600


def _req_str(obj: dict[str, Any], key: str) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val:
        raise PermanentStageError(f"PublicationDocument missing string field {key!r}")
    return val


def _req_int(obj: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    val = obj.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < minimum:
        raise PermanentStageError(f"PublicationDocument invalid integer {key!r}: {val!r}")
    return val


def _req_dict(obj: dict[str, Any], key: str) -> dict[str, Any]:
    val = obj.get(key)
    if not isinstance(val, dict):
        raise PermanentStageError(f"PublicationDocument missing object {key!r}")
    return val


def _parse_rect(raw: Any, label: str) -> NormalizedRect:
    if not isinstance(raw, dict):
        raise PermanentStageError(f"Invalid normalized rect for {label}")
    vals: list[float] = []
    for k in ("x", "y", "w", "h"):
        v = raw.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise PermanentStageError(f"Invalid rect.{k} for {label}")
        vals.append(float(v))
    x, y, w, h = vals
    if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and 0.0 < w <= 1.0 and 0.0 < h <= 1.0):
        raise PermanentStageError(f"Out-of-range rect for {label}")
    return NormalizedRect(x=x, y=y, w=w, h=h)


def _parse_pixel_rect(raw: Any, label: str) -> PixelRect:
    if not isinstance(raw, dict):
        raise PermanentStageError(f"Invalid pixel rect for {label}")
    return PixelRect(
        x=_req_int(raw, "x", minimum=0),
        y=_req_int(raw, "y", minimum=0),
        w=_req_int(raw, "w", minimum=1),
        h=_req_int(raw, "h", minimum=1),
    )


def _parse_bubble(raw: Any) -> PublicationBubble:
    if not isinstance(raw, dict):
        raise PermanentStageError("Invalid bubble entry in PublicationDocument")
    kind = _req_str(raw, "kind")
    anchor = _req_str(raw, "anchor")
    script = _req_str(raw, "script")
    tail = _req_str(raw, "tail_direction")
    if kind not in _VALID_BUBBLE_KINDS or anchor not in _VALID_ANCHORS:
        raise PermanentStageError(f"Invalid bubble kind/anchor: {kind!r}/{anchor!r}")
    if script not in _VALID_SCRIPTS or tail not in _VALID_TAILS:
        raise PermanentStageError(f"Invalid bubble script/tail: {script!r}/{tail!r}")
    speaker = raw.get("speaker")
    if speaker is not None and not isinstance(speaker, str):
        raise PermanentStageError("Invalid bubble speaker")
    return PublicationBubble(
        id=_req_str(raw, "id"),
        beat_id=_req_str(raw, "beat_id"),
        speaker=speaker,
        kind=cast(BubbleKind, kind),
        text=_req_str(raw, "text"),
        language=_req_str(raw, "language"),
        script=cast(TextScript, script),
        anchor=cast(BubbleAnchor, anchor),
        box=_parse_rect(raw.get("box"), "bubble"),
        tail_direction=cast(BubbleTailDirection, tail),
        font_family=_req_str(raw, "font_family"),
    )


def _parse_panel(raw: Any) -> PublicationPanel:
    if not isinstance(raw, dict):
        raise PermanentStageError("Invalid panel entry in PublicationDocument")
    style = _req_str(raw, "style_preset")
    if style not in _VALID_STYLES:
        raise PermanentStageError(f"Invalid panel style_preset: {style!r}")
    raw_beats = raw.get("beat_ids")
    if (
        not isinstance(raw_beats, list)
        or not raw_beats
        or not all(isinstance(b, str) and b for b in raw_beats)
    ):
        raise PermanentStageError("Panel beat_ids must be a non-empty list of strings")
    raw_bubbles = raw.get("bubbles", [])
    if not isinstance(raw_bubbles, list):
        raise PermanentStageError("Panel bubbles must be a list")
    is_placeholder = raw.get("is_placeholder")
    if not isinstance(is_placeholder, bool):
        raise PermanentStageError("Panel is_placeholder must be boolean")
    return PublicationPanel(
        panel_id=_req_str(raw, "panel_id"),
        scene_id=_req_str(raw, "scene_id"),
        beat_ids=tuple(raw_beats),
        reading_order=_req_int(raw, "reading_order", minimum=1),
        box=_parse_rect(raw.get("box"), "panel"),
        frame=_parse_pixel_rect(raw.get("frame"), "panel"),
        image_key=_req_str(raw, "image_key"),
        image_bucket=_req_str(raw, "image_bucket"),
        content_type=_req_str(raw, "content_type"),
        image_width=_req_int(raw, "image_width", minimum=1),
        image_height=_req_int(raw, "image_height", minimum=1),
        style_preset=cast(StylePreset, style),
        is_placeholder=is_placeholder,
        border_width_px=_req_int(raw, "border_width_px", minimum=0),
        border_color=_req_str(raw, "border_color"),
        corner_radius_px=_req_int(raw, "corner_radius_px", minimum=0),
        bubbles=tuple(_parse_bubble(b) for b in raw_bubbles),
    )


def _parse_page(raw: Any) -> PublicationPage:
    if not isinstance(raw, dict):
        raise PermanentStageError("Invalid page entry in PublicationDocument")
    raw_panels = raw.get("panels")
    if not isinstance(raw_panels, list) or not raw_panels:
        raise PermanentStageError("Publication page must contain at least one panel")
    return PublicationPage(
        page_number=_req_int(raw, "page_number", minimum=1),
        layout_id=_req_str(raw, "layout_id"),
        width_px=_req_int(raw, "width_px", minimum=1),
        height_px=_req_int(raw, "height_px", minimum=1),
        background_color=_req_str(raw, "background_color"),
        panels=tuple(_parse_panel(p) for p in raw_panels),
    )


def _parse_page_spec(raw: dict[str, Any]) -> PageSpec:
    fmt = _req_str(raw, "format_preset")
    if fmt not in VALID_PAGE_FORMATS:
        raise PermanentStageError(f"Invalid format_preset: {fmt!r}")
    dpi = _req_int(raw, "dpi", minimum=_MIN_DPI)
    if dpi > _MAX_DPI:
        raise PermanentStageError(f"Invalid dpi: {dpi}")
    return PageSpec(
        format_preset=cast(PageFormatPreset, fmt),
        width_px=_req_int(raw, "width_px", minimum=1),
        height_px=_req_int(raw, "height_px", minimum=1),
        dpi=dpi,
        margin_px=_req_int(raw, "margin_px", minimum=0),
        gutter_px=_req_int(raw, "gutter_px", minimum=0),
        bleed_px=_req_int(raw, "bleed_px", minimum=0),
        background_color=_req_str(raw, "background_color"),
    )


def _parse_typography(raw: dict[str, Any]) -> TypographySpec:
    line_height = raw.get("line_height")
    if isinstance(line_height, bool) or not isinstance(line_height, (int, float)):
        raise PermanentStageError("Invalid typography.line_height")
    if float(line_height) <= 0.0:
        raise PermanentStageError("typography.line_height must be positive")
    return TypographySpec(
        latin_font=_req_str(raw, "latin_font"),
        devanagari_font=_req_str(raw, "devanagari_font"),
        caption_font=_req_str(raw, "caption_font"),
        base_font_size_px=_req_int(raw, "base_font_size_px", minimum=1),
        line_height=float(line_height),
    )


def parse_publication(raw: dict[str, Any]) -> PublicationDocument:
    """Parse and validate a publication.v1.json payload into a PublicationDocument."""
    if raw.get("schema_version") != "1.0":
        version = raw.get("schema_version")
        raise PermanentStageError(f"Unsupported publication schema_version: {version!r}")
    style = _req_str(raw, "style_preset")
    direction = _req_str(raw, "reading_direction")
    if style not in _VALID_STYLES or direction not in _VALID_DIRECTIONS:
        raise PermanentStageError("Invalid publication style_preset or reading_direction")
    raw_pages = raw.get("pages")
    if not isinstance(raw_pages, list) or not raw_pages:
        raise PermanentStageError("PublicationDocument must contain at least one page")
    return PublicationDocument(
        schema_version="1.0",
        publication_id=_req_str(raw, "publication_id"),
        revision_id=_req_str(raw, "revision_id"),
        job_id=_req_str(raw, "job_id"),
        workspace_id=_req_str(raw, "workspace_id"),
        project_id=_req_str(raw, "project_id"),
        page_plan_key=_req_str(raw, "page_plan_key"),
        stylized_key=_req_str(raw, "stylized_key"),
        cache_key=_req_str(raw, "cache_key"),
        composer_id=_req_str(raw, "composer_id"),
        style_preset=cast(StylePreset, style),
        reading_direction=cast(ReadingDirection, direction),
        page_spec=_parse_page_spec(_req_dict(raw, "page_spec")),
        typography=_parse_typography(_req_dict(raw, "typography")),
        pages=tuple(_parse_page(p) for p in raw_pages),
    )
