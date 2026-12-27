"""Unit tests for Stage 7 PagePlannerPort strategies, layouts, and bubble placement."""

from __future__ import annotations

from packages.adapters.page_planner.adapter import (
    HeuristicPagePlanner,
    SinglePagePlanner,
    StubPagePlanner,
    build_page_planner,
)
from packages.adapters.page_planner.layout import (
    classify_bubble_kind,
    compute_crop_box,
    condense_dialogue,
    page_layout,
    place_bubble,
)
from packages.core.domain import NormalizedRect, page_plan_to_dict
from tests.unit.page_plan_fixtures import (
    JOB_ID,
    PRJ_ID,
    WS_ID,
    assert_matches_page_plan_schema,
    sample_analysis,
    sample_story,
)


def test_heuristic_planner_schema_face_avoidance_and_unicode_condensation() -> None:
    planner = HeuristicPagePlanner(max_panels_per_page=6, max_bubble_chars=80)
    res = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=sample_story(beat_count=4),
        analysis=sample_analysis(),
    )
    assert_matches_page_plan_schema(page_plan_to_dict(res.document))
    assert res.planner_id == "heuristic" and len(res.document.pages) == 1
    page = res.document.pages[0]
    assert page.layout_id == "grid_2x2_4"
    assert [p.reading_order for p in page.panels] == [1, 2, 3, 4]

    p1 = page.panels[0]
    assert p1.bubbles[0].anchor != "top_left" and p1.bubbles[0].kind == "shout"
    assert p1.alternate_frame_ids == ("frame_0004",)

    b2 = page.panels[1].bubbles[0]
    assert len(b2.text) <= 80 and b2.text.endswith("…")
    assert "हम आखिरकार" in b2.original_text and b2.language == "hi"
    assert page.panels[2].bubbles[0].kind == "whisper"
    assert page.panels[3].bubbles[0].kind == "caption" and page.panels[3].bubbles[0].speaker is None


def test_target_pages_respects_must_include_and_sparse_content() -> None:
    planner = HeuristicPagePlanner(max_panels_per_page=2)
    res = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=sample_story(beat_count=8),
        analysis=sample_analysis(),
        target_pages=2,
    )
    selected = [b for p in res.document.pages for pnl in p.panels for b in pnl.beat_ids]
    assert len(res.document.pages) == 2 and len(selected) == 4
    assert "beat_007" in selected and "beat_008" in selected
    assert selected == sorted(selected)

    sparse = planner.plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=sample_story(beat_count=2),
        analysis=sample_analysis(),
        target_pages=5,
    )
    assert len(sparse.document.pages) == 2
    assert all(len(page.panels) == 1 for page in sparse.document.pages)


def test_must_include_overflow_preserves_all_protected_beats() -> None:
    overflow = HeuristicPagePlanner(max_panels_per_page=6).plan(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key="s",
        analysis_key="a",
        story=sample_story(beat_count=7, pin_all=True),
        analysis=sample_analysis(),
        target_pages=1,
    )
    kept = [b for page in overflow.document.pages for pnl in page.panels for b in pnl.beat_ids]
    assert len(kept) == 7
    assert len(overflow.document.pages) == 2


def test_layout_helpers_crop_box_and_large_panel_counts() -> None:
    assert classify_bubble_kind(None, "Narration") == "caption"
    assert classify_bubble_kind("c1", "LOOK OUT!") == "shout"
    assert classify_bubble_kind("c1", "...shh") == "whisper"
    assert classify_bubble_kind("c1", "Hello there") == "speech"
    assert condense_dialogue("a   b   c", max_chars=20) == "a b c"
    assert condense_dialogue("word " * 30, max_chars=25).endswith("…")

    layout_id, boxes = page_layout(7)
    assert layout_id == "grid_2x4_7" and len(boxes) == 7
    assert page_layout(0) == ("empty_0", ())

    _, huge = page_layout(450)
    assert len(huge) == 450
    assert all(b.h > 0.0 and b.y + b.h <= 1.0001 and b.x + b.w <= 1.0001 for b in huge)

    _, many = page_layout(120)
    assert len(many) == 120
    assert all(
        b.w > 0.0 and b.h > 0.0 and b.x + b.w <= 1.0001 and b.y + b.h <= 1.0001 for b in many
    )

    crop = compute_crop_box(sample_analysis().frames[1])
    assert 0.0 <= crop.x <= 1.0 and 0.0 <= crop.y <= 1.0
    assert crop.x + crop.w <= 1.0001 and crop.y + crop.h <= 1.0001

    anchor, _ = place_bubble(
        (NormalizedRect(0.0, 0.0, 0.5, 0.4), NormalizedRect(0.5, 0.0, 0.5, 0.4)),
        [],
    )
    assert anchor.startswith("bottom_")


def test_all_planner_backends_conform_to_schema() -> None:
    for backend, expected_cls in (
        ("heuristic", HeuristicPagePlanner),
        ("single_page", SinglePagePlanner),
        ("stub", StubPagePlanner),
    ):
        built = build_page_planner(backend)
        assert isinstance(built, expected_cls)
        out = built.plan(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            story_key="s",
            analysis_key="a",
            story=sample_story(beat_count=4),
            analysis=sample_analysis(),
        )
        assert_matches_page_plan_schema(page_plan_to_dict(out.document))
