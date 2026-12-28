"""Stage 9 PublicationComposerPort adapters (comic draft + deterministic stub)."""

from __future__ import annotations

from typing import Literal

from packages.core.domain import (
    DEFAULT_COMPOSER_DPI,
    DEFAULT_PAGE_FORMAT,
    VALID_PAGE_FORMATS,
    BubbleAnchor,
    BubbleKind,
    BubbleTailDirection,
    NormalizedRect,
    PageFormatPreset,
    PagePlanDocument,
    PageSpec,
    PixelRect,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    PublicationBubble,
    PublicationComposeResult,
    PublicationDocument,
    PublicationPage,
    PublicationPanel,
    StylizedPanel,
    StylizedPanelsDocument,
    TextScript,
    TypographySpec,
)
from packages.core.errors import PublicationCompositionError
from packages.core.ports import PublicationComposerPort

ComposerBackend = Literal["stub", "comic"]

# Base page dimensions in inches (width_in, height_in) at target DPI, or fixed px for webtoon.
_INCHES_BY_PRESET: dict[PageFormatPreset, tuple[float, float]] = {
    "a4_portrait": (8.267, 11.693),
    "us_comic": (6.625, 10.25),
    "square": (8.0, 8.0),
    "webtoon_strip": (3.6, 6.4),
}

_DEVANAGARI_START = 0x0900
_DEVANAGARI_END = 0x097F


def detect_script(text: str) -> TextScript:
    """Classify bubble text as latin, devanagari, or mixed (Hinglish)."""
    has_deva = False
    has_latin = False
    for ch in text:
        code = ord(ch)
        if _DEVANAGARI_START <= code <= _DEVANAGARI_END:
            has_deva = True
        elif ch.isalpha():
            has_latin = True
        if has_deva and has_latin:
            return "mixed"
    if has_deva:
        return "devanagari"
    return "latin"


def _tail_for_bubble(kind: BubbleKind, anchor: BubbleAnchor) -> BubbleTailDirection:
    if kind in ("caption", "sfx"):
        return "none"
    if anchor in ("top_left", "top_center"):
        return "bottom_left"
    if anchor == "top_right":
        return "bottom_right"
    if anchor in ("bottom_left", "bottom_center"):
        return "top_left"
    return "top_right"


def _font_for_bubble(kind: BubbleKind, script: TextScript, typo: TypographySpec) -> str:
    if script in ("devanagari", "mixed"):
        return typo.devanagari_font
    if kind == "caption":
        return typo.caption_font
    return typo.latin_font


def build_page_spec(format_preset: PageFormatPreset, dpi: int) -> PageSpec:
    """Compute pixel page dimensions, margins, gutters, and bleed for a preset and DPI."""
    if format_preset not in VALID_PAGE_FORMATS:
        raise PublicationCompositionError(f"Unsupported page format preset: {format_preset!r}")
    if dpi < 72 or dpi > 600:
        raise PublicationCompositionError(f"DPI must be between 72 and 600, got {dpi}")
    w_in, h_in = _INCHES_BY_PRESET[format_preset]
    width_px = max(1, round(w_in * dpi))
    height_px = max(1, round(h_in * dpi))
    margin_px = max(8, round(min(width_px, height_px) * 0.04))
    gutter_px = max(4, round(min(width_px, height_px) * 0.012))
    bleed_px = max(0, round(dpi * 0.125)) if format_preset != "webtoon_strip" else 0
    return PageSpec(
        format_preset=format_preset,
        width_px=width_px,
        height_px=height_px,
        dpi=dpi,
        margin_px=margin_px,
        gutter_px=gutter_px,
        bleed_px=bleed_px,
    )


def resolve_panel_frame(box: NormalizedRect, spec: PageSpec) -> PixelRect:
    """Project a normalized [0, 1] panel box into the page's printable safe area."""
    safe_w = max(1, spec.width_px - (2 * spec.margin_px))
    safe_h = max(1, spec.height_px - (2 * spec.margin_px))
    half_gutter = spec.gutter_px // 2
    raw_x = spec.margin_px + round(box.x * safe_w) + half_gutter
    raw_y = spec.margin_px + round(box.y * safe_h) + half_gutter
    raw_w = max(1, round(box.w * safe_w) - spec.gutter_px)
    raw_h = max(1, round(box.h * safe_h) - spec.gutter_px)
    x = min(max(0, raw_x), spec.width_px - 1)
    y = min(max(0, raw_y), spec.height_px - 1)
    w = max(1, min(raw_w, spec.width_px - x))
    h = max(1, min(raw_h, spec.height_px - y))
    return PixelRect(x=x, y=y, w=w, h=h)


def _compose_bubble(bubble: PlannedBubble, typo: TypographySpec) -> PublicationBubble:
    script = detect_script(bubble.text)
    return PublicationBubble(
        id=bubble.id,
        beat_id=bubble.beat_id,
        speaker=bubble.speaker,
        kind=bubble.kind,
        text=bubble.text,
        language=bubble.language,
        script=script,
        anchor=bubble.anchor,
        box=bubble.box,
        tail_direction=_tail_for_bubble(bubble.kind, bubble.anchor),
        font_family=_font_for_bubble(bubble.kind, script, typo),
    )


def _compose_panel(
    panel: PlannedPanel,
    stylized: StylizedPanel,
    *,
    panel_bucket: str,
    spec: PageSpec,
    typo: TypographySpec,
    border_width_px: int,
) -> PublicationPanel:
    bubbles = tuple(_compose_bubble(b, typo) for b in panel.bubbles)
    return PublicationPanel(
        panel_id=panel.id,
        scene_id=panel.scene_id,
        beat_ids=panel.beat_ids,
        reading_order=panel.reading_order,
        box=panel.box,
        frame=resolve_panel_frame(panel.box, spec),
        image_key=stylized.object_key,
        image_bucket=panel_bucket,
        content_type=stylized.content_type,
        image_width=stylized.width,
        image_height=stylized.height,
        style_preset=stylized.style_preset,
        is_placeholder=stylized.is_placeholder,
        border_width_px=border_width_px,
        bubbles=bubbles,
    )


def _compose_page(
    page: PlannedPage,
    stylized_by_id: dict[str, StylizedPanel],
    *,
    panel_bucket: str,
    spec: PageSpec,
    typo: TypographySpec,
    border_width_px: int,
) -> PublicationPage:
    panels: list[PublicationPanel] = []
    for planned in page.panels:
        matched = stylized_by_id.get(planned.id)
        if matched is None:
            raise PublicationCompositionError(
                f"Missing stylized asset for panel {planned.id!r} on page {page.page_number}"
            )
        panels.append(
            _compose_panel(
                planned,
                matched,
                panel_bucket=panel_bucket,
                spec=spec,
                typo=typo,
                border_width_px=border_width_px,
            )
        )
    return PublicationPage(
        page_number=page.page_number,
        layout_id=page.layout_id,
        width_px=spec.width_px,
        height_px=spec.height_px,
        background_color=spec.background_color,
        panels=tuple(panels),
    )


class ComicPublicationComposer:
    """Deterministic comic PublicationDocument v1.0 composer."""

    def __init__(
        self,
        *,
        composer_id: str = "comic-composer-v1",
        default_page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT,
        default_dpi: int = DEFAULT_COMPOSER_DPI,
    ) -> None:
        self._composer_id = composer_id
        self._default_page_format = default_page_format
        self._default_dpi = default_dpi

    @property
    def composer_id(self) -> str:
        return self._composer_id

    def compose(
        self,
        *,
        job_id: str,
        workspace_id: str,
        project_id: str,
        page_plan_key: str,
        stylized_key: str,
        cache_key: str,
        panel_bucket: str,
        page_plan: PagePlanDocument,
        stylized: StylizedPanelsDocument,
        page_format: PageFormatPreset | None = None,
        dpi: int | None = None,
    ) -> PublicationComposeResult:
        """Fuse Stage 7 PagePlanDocument and Stage 8 StylizedPanelsDocument into a Publication."""
        spec = build_page_spec(page_format or self._default_page_format, dpi or self._default_dpi)
        typo = TypographySpec(base_font_size_px=max(14, round(spec.dpi * 0.12)))
        border_width_px = max(2, round(spec.dpi / 75))
        stylized_by_id = {panel.panel_id: panel for panel in stylized.panels}
        pages = tuple(
            _compose_page(
                page,
                stylized_by_id,
                panel_bucket=panel_bucket,
                spec=spec,
                typo=typo,
                border_width_px=border_width_px,
            )
            for page in page_plan.pages
        )
        doc = PublicationDocument(
            publication_id=f"pub_{job_id}",
            revision_id="rev_1",
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            page_plan_key=page_plan_key,
            stylized_key=stylized_key,
            cache_key=cache_key,
            composer_id=self._composer_id,
            style_preset=stylized.style_preset,
            reading_direction=page_plan.reading_direction,
            page_spec=spec,
            typography=typo,
            pages=pages,
        )
        return PublicationComposeResult(composer_id=self._composer_id, document=doc)


class StubPublicationComposer(ComicPublicationComposer):
    """Lightweight deterministic stub composer for tests and local runs."""

    def __init__(self) -> None:
        super().__init__(composer_id="stub-composer-v1")


def build_publication_composer(
    backend: ComposerBackend,
    *,
    page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT,
    dpi: int = DEFAULT_COMPOSER_DPI,
) -> PublicationComposerPort:
    """Factory constructing the configured PublicationComposerPort adapter."""
    if backend == "stub":
        return StubPublicationComposer()
    return ComicPublicationComposer(default_page_format=page_format, default_dpi=dpi)
