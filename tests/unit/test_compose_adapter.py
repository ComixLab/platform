"""Unit tests for Stage 9 PublicationComposerPort adapters and geometry/script logic."""

from __future__ import annotations

import dataclasses

import pytest
from pydantic import ValidationError

from apps.api.publication_dto import PublicationResponse
from packages.adapters.page_planner.layout import page_layout
from packages.adapters.publication_composer import (
    ComicPublicationComposer,
    StubPublicationComposer,
    build_publication_composer,
)
from packages.adapters.publication_composer.adapter import (
    build_page_spec,
    detect_script,
    resolve_panel_frame,
)
from packages.core.domain import (
    PANEL_GAP_RATIO,
    ComposeRequest,
    NormalizedRect,
    StylizedPanelsDocument,
    publication_to_dict,
)
from packages.core.errors import PublicationCompositionError
from tests.unit.compose_fixtures import (
    JOB_ID,
    PANEL_BUCKET,
    PRJ_ID,
    WS_ID,
    assert_matches_publication_schema,
    sample_page_plan,
    sample_stylized,
)


def _sample_request() -> ComposeRequest:
    plan = sample_page_plan()
    plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.1234567890ab.v1.json"
    return ComposeRequest(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        page_plan_key=plan_key,
        stylized_key=f"{WS_ID}/{PRJ_ID}/stylized/{JOB_ID}/stylized.abcdef123456.v1.json",
        cache_key="compose_cache_001",
        panel_bucket=PANEL_BUCKET,
        page_plan=plan,
        stylized=sample_stylized(plan_key),
    )


def test_detect_script_classifies_latin_devanagari_and_mixed() -> None:
    assert detect_script("Hello comic world!") == "latin"
    assert detect_script("नमस्ते दुनिया") == "devanagari"
    assert detect_script("Next day at मुंबई Central") == "mixed"
    assert detect_script("12345 !?!") == "latin"


def test_build_page_spec_dimensions_and_validation() -> None:
    a4 = build_page_spec("a4_portrait", 300)
    assert (a4.width_px, a4.height_px, a4.dpi) == (2480, 3508, 300)
    assert a4.margin_px > 0 and a4.gutter_px > 0 and a4.bleed_px > 0

    webtoon = build_page_spec("webtoon_strip", 300)
    assert webtoon.bleed_px == 0 and webtoon.width_px == 1080 and webtoon.height_px == 1920

    with pytest.raises(PublicationCompositionError, match="Unsupported page format"):
        build_page_spec("tabloid", 300)  # type: ignore[arg-type]
    with pytest.raises(PublicationCompositionError, match="DPI"):
        build_page_spec("a4_portrait", 50)


def test_resolve_panel_frame_agrees_with_page_spec_for_real_planner_boxes() -> None:
    spec = build_page_spec("a4_portrait", 300)
    _, boxes = page_layout(2)
    first, second = (resolve_panel_frame(b, spec) for b in boxes)
    # The planner box already carries margin and gap: they must appear once, not twice.
    assert abs(first.x - spec.margin_px) <= 1
    assert abs(spec.width_px - (first.x + first.w) - spec.margin_px) <= 1
    vertical_gap = second.y - (first.y + first.h)
    assert abs(vertical_gap - round(spec.height_px * PANEL_GAP_RATIO)) <= 1
    _, splash = page_layout(1)
    full = resolve_panel_frame(splash[0], spec)
    assert abs(full.x - spec.margin_px) <= 1
    assert abs(spec.width_px - (full.x + full.w) - spec.margin_px) <= 1


def test_comic_composer_fuses_plan_and_stylized_into_valid_schema() -> None:
    result = ComicPublicationComposer().compose(_sample_request())
    doc = result.document
    assert doc.publication_id == f"pub_{JOB_ID}"
    assert doc.revision_id == "rev_1"
    assert len(doc.pages) == 1 and len(doc.pages[0].panels) == 2
    b1, b2 = doc.pages[0].panels[0].bubbles
    b3 = doc.pages[0].panels[1].bubbles[0]
    assert (b1.script, b1.font_family, b1.tail_direction) == ("latin", "Comic Neue", "bottom_left")
    assert (b2.script, b2.font_family, b2.tail_direction) == (
        "devanagari",
        "Baloo 2",
        "bottom_right",
    )
    assert b3.script == "mixed" and b3.font_family == "Baloo 2" and b3.tail_direction == "none"
    assert_matches_publication_schema(publication_to_dict(doc))


def test_comic_composer_normalizes_empty_language_and_rejects_degenerate_boxes() -> None:
    req = _sample_request()
    page = req.page_plan.pages[0]
    p1 = page.panels[0]
    empty_lang_bubbles = (
        dataclasses.replace(p1.bubbles[0], language=""),
        dataclasses.replace(p1.bubbles[1], language="  "),
    )
    plan_empty_lang = dataclasses.replace(
        req.page_plan,
        pages=(
            dataclasses.replace(
                page, panels=(dataclasses.replace(p1, bubbles=empty_lang_bubbles), page.panels[1])
            ),
        ),
    )
    doc = ComicPublicationComposer().compose(
        dataclasses.replace(req, page_plan=plan_empty_lang)
    ).document
    assert [b.language for b in doc.pages[0].panels[0].bubbles] == ["und", "hi"]
    assert_matches_publication_schema(publication_to_dict(doc))

    bad_panel = dataclasses.replace(p1, box=NormalizedRect(x=0.0, y=0.0, w=0.0, h=1.0))
    bad_plan = dataclasses.replace(
        req.page_plan, pages=(dataclasses.replace(page, panels=(bad_panel, page.panels[1])),)
    )
    with pytest.raises(PublicationCompositionError, match="Degenerate box"):
        ComicPublicationComposer().compose(dataclasses.replace(req, page_plan=bad_plan))


def test_comic_composer_raises_when_stylized_panel_missing() -> None:
    req = _sample_request()
    full = req.stylized
    partial = StylizedPanelsDocument(
        schema_version="1.0",
        job_id=full.job_id,
        workspace_id=full.workspace_id,
        project_id=full.project_id,
        page_plan_key=full.page_plan_key,
        cache_key=full.cache_key,
        stylizer_id=full.stylizer_id,
        style_preset=full.style_preset,
        panels=(full.panels[0],),
    )
    with pytest.raises(PublicationCompositionError, match="panel_2"):
        ComicPublicationComposer().compose(dataclasses.replace(req, stylized=partial))


def test_build_publication_composer_factory_and_dto_strictness() -> None:
    stub = build_publication_composer("stub", page_format="square", dpi=150)
    assert isinstance(stub, StubPublicationComposer)
    stub_doc = stub.compose(_sample_request()).document
    assert (stub_doc.page_spec.format_preset, stub_doc.page_spec.dpi) == ("square", 150)

    comic = build_publication_composer("comic", page_format="square", dpi=150)
    assert isinstance(comic, ComicPublicationComposer) and comic.composer_id == "comic-composer-v1"

    payload = publication_to_dict(stub_doc)
    payload["pages"][0]["panels"][0]["beat_ids"] = [""]
    with pytest.raises(ValidationError):
        PublicationResponse.model_validate(payload)
    payload["pages"][0]["panels"][0]["beat_ids"] = ["beat_1"]
    payload["pages"][0]["panels"][0]["box"]["w"] = 0.0
    with pytest.raises(ValidationError):
        PublicationResponse.model_validate(payload)


def test_composer_rejects_panel_box_extending_past_page_edge() -> None:
    request = _sample_request()
    panel = request.page_plan.pages[0].panels[0]
    bad_panel = dataclasses.replace(panel, box=NormalizedRect(x=0.8, y=0.0, w=0.5, h=0.5))
    first_page = request.page_plan.pages[0]
    page = dataclasses.replace(first_page, panels=(bad_panel, *first_page.panels[1:]))
    plan = dataclasses.replace(request.page_plan, pages=(page,))
    with pytest.raises(PublicationCompositionError, match="beyond the page"):
        ComicPublicationComposer().compose(dataclasses.replace(request, page_plan=plan))
