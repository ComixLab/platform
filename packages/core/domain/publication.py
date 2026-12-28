"""Stage 9 PublicationDocument v1.0 domain models (editable comic draft)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from packages.core.domain.page_plan import (
    BubbleAnchor,
    BubbleKind,
    NormalizedRect,
    PagePlanDocument,
    ReadingDirection,
)
from packages.core.domain.stylize import StylePreset, StylizedPanelsDocument

PublicationFormat = Literal["comic"]
PageFormatPreset = Literal["a4_portrait", "us_comic", "square", "webtoon_strip"]
TextScript = Literal["latin", "devanagari", "mixed"]
BubbleTailDirection = Literal["none", "bottom_left", "bottom_right", "top_left", "top_right"]

VALID_PAGE_FORMATS: frozenset[str] = frozenset(
    {"a4_portrait", "us_comic", "square", "webtoon_strip"}
)
DEFAULT_PAGE_FORMAT: PageFormatPreset = "a4_portrait"
DEFAULT_COMPOSER_DPI = 300
# Page grid shared by Stage 7 (its boxes already include these) and Stage 9 (PageSpec px values),
# as fractions of the page edge (width for margin_px/gutter_px): `frame`, `box`, `page_spec` agree.
PAGE_MARGIN_RATIO = 0.03
PANEL_GAP_RATIO = 0.03


@dataclass(frozen=True)
class PixelRect:
    """Axis-aligned rectangle in integer page pixels."""

    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class PageSpec:
    """Physical and canvas dimensions shared by all pages in a publication."""

    format_preset: PageFormatPreset
    width_px: int
    height_px: int
    dpi: int
    margin_px: int
    gutter_px: int
    bleed_px: int
    background_color: str = "#ffffff"


@dataclass(frozen=True)
class TypographySpec:
    """Default font stack supporting English, Hindi (Devanagari), and Hinglish."""

    latin_font: str = "Comic Neue"
    devanagari_font: str = "Baloo 2"
    caption_font: str = "Inter"
    base_font_size_px: int = 36
    line_height: float = 1.25


@dataclass(frozen=True)
class PublicationBubble:
    """One editable speech, thought, caption, or SFX bubble inside a panel."""

    id: str
    beat_id: str
    speaker: str | None
    kind: BubbleKind
    text: str
    language: str
    script: TextScript
    anchor: BubbleAnchor
    box: NormalizedRect
    tail_direction: BubbleTailDirection
    font_family: str


@dataclass(frozen=True)
class PublicationPanel:
    """One placed comic panel fusing page geometry, stylized artwork, and bubbles."""

    panel_id: str
    scene_id: str
    beat_ids: tuple[str, ...]
    reading_order: int
    box: NormalizedRect
    frame: PixelRect
    image_key: str
    image_bucket: str
    content_type: str
    image_width: int
    image_height: int
    style_preset: StylePreset
    is_placeholder: bool
    border_width_px: int = 4
    border_color: str = "#111111"
    corner_radius_px: int = 0
    bubbles: tuple[PublicationBubble, ...] = ()


@dataclass(frozen=True)
class PublicationPage:
    """One composed comic page ready for the interactive editor and Stage 10 export."""

    page_number: int
    layout_id: str
    width_px: int
    height_px: int
    background_color: str = "#ffffff"
    panels: tuple[PublicationPanel, ...] = ()


@dataclass(frozen=True)
class PublicationDocument:
    """Versioned Stage 9 editable Publication draft (publication.v1.json)."""

    publication_id: str
    revision_id: str
    job_id: str
    workspace_id: str
    project_id: str
    page_plan_key: str
    stylized_key: str
    cache_key: str
    composer_id: str
    style_preset: StylePreset
    page_spec: PageSpec
    typography: TypographySpec
    pages: tuple[PublicationPage, ...] = ()
    format: PublicationFormat = "comic"
    reading_direction: ReadingDirection = "ltr"
    schema_version: Literal["1.0"] = "1.0"


@dataclass(frozen=True)
class ComposeRequest:
    """Inputs passed to PublicationComposerPort.compose."""

    job_id: str
    workspace_id: str
    project_id: str
    page_plan_key: str
    stylized_key: str
    cache_key: str
    panel_bucket: str
    page_plan: PagePlanDocument
    stylized: StylizedPanelsDocument
    page_format: PageFormatPreset | None = None
    dpi: int | None = None


@dataclass(frozen=True)
class PublicationComposeResult:
    """Output returned by a PublicationComposerPort adapter."""

    composer_id: str
    document: PublicationDocument


def _rect_to_dict(rect: NormalizedRect) -> dict[str, float]:
    return {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h}


def _pixel_rect_to_dict(rect: PixelRect) -> dict[str, int]:
    return {"x": rect.x, "y": rect.y, "w": rect.w, "h": rect.h}


def _bubble_to_dict(bubble: PublicationBubble) -> dict[str, Any]:
    return {
        "id": bubble.id,
        "beat_id": bubble.beat_id,
        "speaker": bubble.speaker,
        "kind": bubble.kind,
        "text": bubble.text,
        "language": bubble.language,
        "script": bubble.script,
        "anchor": bubble.anchor,
        "box": _rect_to_dict(bubble.box),
        "tail_direction": bubble.tail_direction,
        "font_family": bubble.font_family,
    }


def _panel_to_dict(panel: PublicationPanel) -> dict[str, Any]:
    return {
        "panel_id": panel.panel_id,
        "scene_id": panel.scene_id,
        "beat_ids": list(panel.beat_ids),
        "reading_order": panel.reading_order,
        "box": _rect_to_dict(panel.box),
        "frame": _pixel_rect_to_dict(panel.frame),
        "image_key": panel.image_key,
        "image_bucket": panel.image_bucket,
        "content_type": panel.content_type,
        "image_width": panel.image_width,
        "image_height": panel.image_height,
        "style_preset": panel.style_preset,
        "is_placeholder": panel.is_placeholder,
        "border_width_px": panel.border_width_px,
        "border_color": panel.border_color,
        "corner_radius_px": panel.corner_radius_px,
        "bubbles": [_bubble_to_dict(b) for b in panel.bubbles],
    }


def _page_to_dict(page: PublicationPage) -> dict[str, Any]:
    return {
        "page_number": page.page_number,
        "layout_id": page.layout_id,
        "width_px": page.width_px,
        "height_px": page.height_px,
        "background_color": page.background_color,
        "panels": [_panel_to_dict(p) for p in page.panels],
    }


def _page_spec_to_dict(spec: PageSpec) -> dict[str, Any]:
    return {
        "format_preset": spec.format_preset,
        "width_px": spec.width_px,
        "height_px": spec.height_px,
        "dpi": spec.dpi,
        "margin_px": spec.margin_px,
        "gutter_px": spec.gutter_px,
        "bleed_px": spec.bleed_px,
        "background_color": spec.background_color,
    }


def _typography_to_dict(typo: TypographySpec) -> dict[str, Any]:
    return {
        "latin_font": typo.latin_font,
        "devanagari_font": typo.devanagari_font,
        "caption_font": typo.caption_font,
        "base_font_size_px": typo.base_font_size_px,
        "line_height": typo.line_height,
    }


def publication_to_dict(doc: PublicationDocument) -> dict[str, Any]:
    """Serialize PublicationDocument strictly conforming to publication.v1.json."""
    return {
        "schema_version": doc.schema_version,
        "publication_id": doc.publication_id,
        "revision_id": doc.revision_id,
        "format": doc.format,
        "job_id": doc.job_id,
        "workspace_id": doc.workspace_id,
        "project_id": doc.project_id,
        "page_plan_key": doc.page_plan_key,
        "stylized_key": doc.stylized_key,
        "cache_key": doc.cache_key,
        "composer_id": doc.composer_id,
        "style_preset": doc.style_preset,
        "reading_direction": doc.reading_direction,
        "page_spec": _page_spec_to_dict(doc.page_spec),
        "typography": _typography_to_dict(doc.typography),
        "pages": [_page_to_dict(page) for page in doc.pages],
    }
