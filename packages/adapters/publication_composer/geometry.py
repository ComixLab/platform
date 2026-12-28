"""Page geometry for Stage 9: pixel page specs and Stage 7 box projection/validation."""

from __future__ import annotations

from packages.core.domain import (
    PAGE_MARGIN_RATIO,
    PANEL_GAP_RATIO,
    VALID_PAGE_FORMATS,
    NormalizedRect,
    PageFormatPreset,
    PageSpec,
    PixelRect,
)
from packages.core.errors import PublicationCompositionError

# Base page dimensions in inches (width_in, height_in) at target DPI, or fixed px for webtoon.
_INCHES_BY_PRESET: dict[PageFormatPreset, tuple[float, float]] = {
    "a4_portrait": (8.267, 11.693),
    "us_comic": (6.625, 10.25),
    "square": (8.0, 8.0),
    "webtoon_strip": (3.6, 6.4),
}

_MIN_DPI = 72
_MAX_DPI = 600


# Float slack so planner boxes that end exactly on the page edge are not rejected.
_EDGE_TOLERANCE = 1e-6


def require_positive_rect(rect: NormalizedRect, label: str) -> NormalizedRect:
    if not (0.0 <= rect.x <= 1.0 and 0.0 <= rect.y <= 1.0):
        raise PublicationCompositionError(f"Out-of-bounds origin for {label}: {rect}")
    if not (0.0 < rect.w <= 1.0 and 0.0 < rect.h <= 1.0):
        raise PublicationCompositionError(f"Degenerate box dimensions for {label}: {rect}")
    if rect.x + rect.w > 1.0 + _EDGE_TOLERANCE or rect.y + rect.h > 1.0 + _EDGE_TOLERANCE:
        raise PublicationCompositionError(f"Box extends beyond the page for {label}: {rect}")
    return rect


def build_page_spec(format_preset: PageFormatPreset, dpi: int) -> PageSpec:
    """Compute pixel page dimensions, margins, gutters, and bleed for a preset and DPI."""
    if format_preset not in VALID_PAGE_FORMATS:
        raise PublicationCompositionError(f"Unsupported page format preset: {format_preset!r}")
    if dpi < _MIN_DPI or dpi > _MAX_DPI:
        raise PublicationCompositionError(f"DPI must be between 72 and 600, got {dpi}")
    w_in, h_in = _INCHES_BY_PRESET[format_preset]
    width_px = max(1, round(w_in * dpi))
    height_px = max(1, round(h_in * dpi))
    # Horizontal px values: the planner applies the same ratios to page width and page height.
    margin_px = round(width_px * PAGE_MARGIN_RATIO)
    gutter_px = round(width_px * PANEL_GAP_RATIO)
    bleed_px = max(0, round(dpi * 0.125)) if format_preset != "webtoon_strip" else 0
    return PageSpec(
        format_preset=format_preset, width_px=width_px, height_px=height_px,
        dpi=dpi, margin_px=margin_px, gutter_px=gutter_px, bleed_px=bleed_px,
    )


def resolve_panel_frame(box: NormalizedRect, spec: PageSpec) -> PixelRect:
    """Project a Stage 7 page-relative box onto the page's pixel grid.

    Stage 7 boxes already include the outer margin and panel gap (``PAGE_MARGIN_RATIO`` /
    ``PANEL_GAP_RATIO``), so applying margins again would contradict ``page_spec`` and ``box``.
    """
    x = min(max(0, round(box.x * spec.width_px)), spec.width_px - 1)
    y = min(max(0, round(box.y * spec.height_px)), spec.height_px - 1)
    w = max(1, min(round(box.w * spec.width_px), spec.width_px - x))
    h = max(1, min(round(box.h * spec.height_px), spec.height_px - y))
    return PixelRect(x=x, y=y, w=w, h=h)
