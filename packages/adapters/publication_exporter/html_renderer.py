"""Shared HTML5/CSS/SVG comic renderer for Stage 10 exports and editor parity.

HTML/CSS handles multi-line wrapping and Hindi/Devanagari conjunct (matra) shaping in
Chromium; inline SVG renders crisp vector speech-bubble shapes and directional tails.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

from packages.core.domain import (
    BubbleTailDirection,
    ExportTarget,
    PublicationBubble,
    PublicationDocument,
    PublicationPage,
    PublicationPanel,
    TypographySpec,
)

_MM_PER_INCH = 25.4
_CSS_DPI = 96.0  # Chromium maps one CSS px to 1/96 inch when printing
_PCT = 100.0
_SVG_VIEW = 100.0


def _pct(value: float) -> str:
    return f"{value * _PCT:.4f}%"


def _font_stack(typo: TypographySpec) -> str:
    latin = html.escape(typo.latin_font)
    deva = html.escape(typo.devanagari_font)
    cap = html.escape(typo.caption_font)
    return f"'{latin}', '{deva}', 'Noto Sans Devanagari', '{cap}', sans-serif"


def _build_stylesheet(doc: PublicationDocument, target: ExportTarget) -> str:
    spec = doc.page_spec
    typo = doc.typography
    width_mm = (spec.width_px / spec.dpi) * _MM_PER_INCH
    height_mm = (spec.height_px / spec.dpi) * _MM_PER_INCH
    page_bg = "#ffffff" if target == "print" else "#f8f9fa"
    shadow = "none" if target == "print" else "0 4px 16px rgba(0, 0, 0, 0.12)"
    stack = _font_stack(typo)
    cap_font = html.escape(typo.caption_font)
    dev_font = html.escape(typo.devanagari_font)
    cap_stack = f"'{cap_font}', '{dev_font}', sans-serif"
    return "\n".join(
        [
            f"@page {{ size: {width_mm:.2f}mm {height_mm:.2f}mm; margin: 0; }}",
            "* { box-sizing: border-box; -webkit-print-color-adjust: exact;"
            " print-color-adjust: exact; }",
            f"body {{ margin: 0; padding: 0; background: {page_bg}; font-family: {stack}; }}",
            f".comic-page {{ position: relative; overflow: hidden;"
            f" box-shadow: {shadow}; break-after: page; page-break-after: always; }}",
            ".comic-page:last-child { break-after: auto; page-break-after: auto; }",
            # Pages are laid out in composer pixels (dpi-dependent) but @page is physical:
            # zoom the whole page (borders, fonts, boxes) to CSS-px scale for print only.
            f"@media print {{ .comic-page {{ zoom: {_CSS_DPI / spec.dpi:.6f}; }} }}",
            ".comic-panel { position: absolute; overflow: hidden; background: #e9ecef; }",
            ".comic-panel img { width: 100%; height: 100%; object-fit: cover; display: block; }",
            ".panel-placeholder { width: 100%; height: 100%; display: flex; align-items: center;"
            " justify-content: center; color: #495057; font-size: 14px; }",
            ".bubble-layer { position: absolute; inset: 0; pointer-events: none; }",
            ".bubble-svg { position: absolute; inset: 0; width: 100%; height: 100%; }",
            f".bubble-box {{ position: absolute; display: flex; align-items: center;"
            f" justify-content: center; text-align: center; padding: 6px 10px;"
            f" font-size: {typo.base_font_size_px}px; line-height: {typo.line_height};"
            " color: #111111; word-wrap: break-word; overflow-wrap: anywhere; }",
            f".bubble-caption {{ font-family: {cap_stack}; font-style: italic; }}",
            ".bubble-sfx { font-weight: 800; text-transform: uppercase; letter-spacing: 0.04em; }",
        ]
    )


def _panel_img_markup(panel: PublicationPanel, panel_images: dict[str, Path]) -> str:
    img_path = panel_images.get(panel.panel_id)
    if img_path is not None and img_path.is_file():
        encoded = base64.b64encode(img_path.read_bytes()).decode("ascii")
        mime = html.escape(panel.content_type or "image/jpeg")
        alt = html.escape(panel.panel_id)
        return f'<img src="data:{mime};base64,{encoded}" alt="{alt}" />'
    return f'<div class="panel-placeholder">{html.escape(panel.panel_id)}</div>'


def _tail_polygon(
    cx: float, cy: float, rx: float, ry: float, direction: BubbleTailDirection
) -> str:
    if direction == "none":
        return ""
    dx = -rx * 0.7 if "left" in direction else rx * 0.7
    dy = ry * 1.45 if "bottom" in direction else -ry * 1.45
    tx = max(0.0, min(_SVG_VIEW, cx + dx))
    ty = max(0.0, min(_SVG_VIEW, cy + dy))
    return (
        f'<polygon points="{cx - 1.4:.3f},{cy:.3f} {cx + 1.4:.3f},{cy:.3f} '
        f'{tx:.3f},{ty:.3f}" fill="#ffffff" stroke="#111111" stroke-width="0.35" />'
    )


def _bubble_svg_shape(bubble: PublicationBubble) -> str:
    box = bubble.box
    cx = (box.x + box.w / 2.0) * _SVG_VIEW
    cy = (box.y + box.h / 2.0) * _SVG_VIEW
    rx = max(box.w * _SVG_VIEW / 2.0, 0.5)
    ry = max(box.h * _SVG_VIEW / 2.0, 0.5)
    if bubble.kind == "caption":
        return (
            f'<rect x="{box.x * _SVG_VIEW:.3f}" y="{box.y * _SVG_VIEW:.3f}" '
            f'width="{box.w * _SVG_VIEW:.3f}" height="{box.h * _SVG_VIEW:.3f}" '
            'rx="0.6" fill="#fff8dc" stroke="#111111" stroke-width="0.35" />'
        )
    dash = ' stroke-dasharray="1.2 0.8"' if bubble.kind == "thought" else ""
    tail = _tail_polygon(cx, cy, rx, ry, bubble.tail_direction)
    fill = "#fff3b0" if bubble.kind == "sfx" else "#ffffff"
    ellipse = (
        f'<ellipse cx="{cx:.3f}" cy="{cy:.3f}" rx="{rx:.3f}" ry="{ry:.3f}" '
        f'fill="{fill}" stroke="#111111" stroke-width="0.35"{dash} />'
    )
    return f"{tail}{ellipse}"


def _bubble_text_markup(bubble: PublicationBubble, fallback_stack: str) -> str:
    box = bubble.box
    extra_cls = ""
    if bubble.kind == "caption":
        extra_cls = " bubble-caption"
    elif bubble.kind == "sfx":
        extra_cls = " bubble-sfx"
    family = html.escape(bubble.font_family)
    style = (
        f"left:{_pct(box.x)};top:{_pct(box.y)};width:{_pct(box.w)};height:{_pct(box.h)};"
        f"font-family:'{family}', {fallback_stack};"
    )
    return (
        f'<div class="bubble-box{extra_cls}" lang="{html.escape(bubble.language)}" '
        f'data-bubble-id="{html.escape(bubble.id)}" data-script="{html.escape(bubble.script)}" '
        f'style="{style}">{html.escape(bubble.text)}</div>'
    )


def _render_panel(
    panel: PublicationPanel, panel_images: dict[str, Path], fallback_stack: str
) -> str:
    box = panel.box
    border = f"{panel.border_width_px}px solid {html.escape(panel.border_color)}"
    style = (
        f"left:{_pct(box.x)};top:{_pct(box.y)};width:{_pct(box.w)};height:{_pct(box.h)};"
        f"border:{border};border-radius:{panel.corner_radius_px}px;"
    )
    svg_shapes = "".join(_bubble_svg_shape(b) for b in panel.bubbles)
    svg_markup = (
        f'<svg class="bubble-svg" viewBox="0 0 100 100" preserveAspectRatio="none">'
        f"{svg_shapes}</svg>"
        if svg_shapes
        else ""
    )
    text_markup = "".join(_bubble_text_markup(b, fallback_stack) for b in panel.bubbles)
    return (
        f'<div class="comic-panel" data-panel-id="{html.escape(panel.panel_id)}" '
        f'style="{style}">{_panel_img_markup(panel, panel_images)}'
        f'<div class="bubble-layer">{svg_markup}{text_markup}</div></div>'
    )


def _render_page(
    page: PublicationPage, panel_images: dict[str, Path], fallback_stack: str
) -> str:
    panels_html = "".join(
        _render_panel(panel, panel_images, fallback_stack) for panel in page.panels
    )
    style = (
        f"width:{page.width_px}px;height:{page.height_px}px;"
        f"background:{html.escape(page.background_color)};"
    )
    return (
        f'<section class="comic-page" data-page-number="{page.page_number}" style="{style}">'
        f"{panels_html}</section>"
    )


def render_publication_html(
    publication: PublicationDocument,
    panel_images: dict[str, Path],
    *,
    target: ExportTarget = "screen",
    font_css: str = "",
) -> str:
    """Render a PublicationDocument v1.0 into a self-contained HTML5/CSS/SVG document.

    ``font_css`` carries base64 ``@font-face`` rules so the output renders identically
    without the fonts installed on the viewing machine.
    """
    title = html.escape(f"ComixLab {publication.publication_id}")
    direction = "rtl" if publication.reading_direction == "rtl" else "ltr"
    css = _build_stylesheet(publication, target)
    stack = _font_stack(publication.typography)
    pages_html = "".join(
        _render_page(page, panel_images, stack) for page in publication.pages
    )
    return (
        f'<!DOCTYPE html><html lang="en" dir="{direction}"><head>'
        f'<meta charset="utf-8" /><title>{title}</title>'
        f"<style>{font_css}\n{css}</style></head><body>{pages_html}</body></html>"
    )
