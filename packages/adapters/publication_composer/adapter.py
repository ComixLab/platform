"""Stage 9 PublicationComposerPort adapters (comic draft + deterministic stub)."""

from __future__ import annotations

from typing import Literal

from packages.adapters.publication_composer.geometry import (
    build_page_spec,
    require_positive_rect,
    resolve_panel_frame,
)
from packages.core.domain import (
    DEFAULT_COMPOSER_DPI,
    DEFAULT_PAGE_FORMAT,
    BubbleAnchor,
    BubbleKind,
    BubbleTailDirection,
    ComposeRequest,
    PageFormatPreset,
    PageSpec,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    PublicationBubble,
    PublicationComposeResult,
    PublicationDocument,
    PublicationPage,
    PublicationPanel,
    StylizedPanel,
    TextScript,
    TypographySpec,
)
from packages.core.errors import PublicationCompositionError
from packages.core.ports import PublicationComposerPort

ComposerBackend = Literal["stub", "comic"]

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


def _normalize_language(language: str, script: TextScript) -> str:
    return language.strip() or ("hi" if script == "devanagari" else "und")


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


def _compose_bubble(bubble: PlannedBubble, typo: TypographySpec) -> PublicationBubble:
    box = require_positive_rect(bubble.box, f"bubble {bubble.id!r}")
    script = detect_script(bubble.text)
    return PublicationBubble(
        id=bubble.id,
        beat_id=bubble.beat_id,
        speaker=bubble.speaker,
        kind=bubble.kind,
        text=bubble.text,
        language=_normalize_language(bubble.language, script),
        script=script,
        anchor=bubble.anchor,
        box=box,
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
    box = require_positive_rect(panel.box, f"panel {panel.id!r}")
    if any(not beat_id for beat_id in panel.beat_ids):
        raise PublicationCompositionError(f"Empty beat_id in panel {panel.id!r}")
    bubbles = tuple(_compose_bubble(b, typo) for b in panel.bubbles)
    return PublicationPanel(
        panel_id=panel.id,
        scene_id=panel.scene_id,
        beat_ids=panel.beat_ids,
        reading_order=panel.reading_order,
        box=box,
        frame=resolve_panel_frame(box, spec),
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
                planned, matched, panel_bucket=panel_bucket,
                spec=spec, typo=typo, border_width_px=border_width_px,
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

    def compose(self, request: ComposeRequest) -> PublicationComposeResult:
        """Fuse Stage 7 PagePlanDocument and Stage 8 StylizedPanelsDocument into a Publication."""
        spec = build_page_spec(
            request.page_format or self._default_page_format, request.dpi or self._default_dpi
        )
        typo = TypographySpec(base_font_size_px=max(14, round(spec.dpi * 0.12)))
        border_width_px = max(2, round(spec.dpi / 75))
        stylized_by_id = {panel.panel_id: panel for panel in request.stylized.panels}
        pages = tuple(
            _compose_page(
                page,
                stylized_by_id,
                panel_bucket=request.panel_bucket,
                spec=spec,
                typo=typo,
                border_width_px=border_width_px,
            )
            for page in request.page_plan.pages
        )
        doc = PublicationDocument(
            publication_id=f"pub_{request.job_id}",
            revision_id="rev_1",
            job_id=request.job_id,
            workspace_id=request.workspace_id,
            project_id=request.project_id,
            page_plan_key=request.page_plan_key,
            stylized_key=request.stylized_key,
            cache_key=request.cache_key,
            composer_id=self._composer_id,
            style_preset=request.stylized.style_preset,
            reading_direction=request.page_plan.reading_direction,
            page_spec=spec,
            typography=typo,
            pages=pages,
        )
        return PublicationComposeResult(composer_id=self._composer_id, document=doc)


class StubPublicationComposer(ComicPublicationComposer):
    """Lightweight deterministic stub composer for tests and local runs."""

    def __init__(
        self,
        *,
        default_page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT,
        default_dpi: int = DEFAULT_COMPOSER_DPI,
    ) -> None:
        super().__init__(
            composer_id="stub-composer-v1",
            default_page_format=default_page_format,
            default_dpi=default_dpi,
        )


def build_publication_composer(
    backend: ComposerBackend,
    *,
    page_format: PageFormatPreset = DEFAULT_PAGE_FORMAT,
    dpi: int = DEFAULT_COMPOSER_DPI,
) -> PublicationComposerPort:
    """Factory constructing the configured PublicationComposerPort adapter."""
    if backend == "stub":
        return StubPublicationComposer(default_page_format=page_format, default_dpi=dpi)
    return ComicPublicationComposer(default_page_format=page_format, default_dpi=dpi)
