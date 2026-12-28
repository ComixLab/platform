"""Shared fixtures and schema assertion helpers for Stage 9 compose tests."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from apps.api.publication_dto import PublicationResponse
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.core.domain import (
    NormalizedRect,
    PagePlanDocument,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    StylizedPanel,
    StylizedPanelsDocument,
    page_plan_to_dict,
    stylized_panels_to_dict,
)

WS_ID = "ws_stage9"
PRJ_ID = "prj_stage9"
JOB_ID = "job_stage9"
WORKING_BUCKET = "cxl-working-media-dev"
STORY_BUCKET = "cxl-story-documents-dev"
PANEL_BUCKET = "cxl-panel-assets-dev"
PUBLICATION_SCHEMA = json.loads(
    Path("packages/schemas/publication.v1.json").read_text(encoding="utf-8")
)


def upload_json(storage: InMemoryStorageAdapter, key: str, payload: dict[str, Any]) -> None:
    """Upload a JSON object into STORY_BUCKET under ``key``."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "doc.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        storage.upload_file(
            bucket=STORY_BUCKET, object_key=key, src_path=path, content_type="application/json"
        )


def sample_page_plan() -> PagePlanDocument:
    """Build a deterministic 2-panel PagePlanDocument with English, Hindi, and Hinglish bubbles."""
    p1 = PlannedPanel(
        id="panel_1",
        scene_id="scene_1",
        beat_ids=("beat_1",),
        frame_id="frame_1",
        frame_object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/f1.jpg",
        alternate_frame_ids=(),
        reading_order=1,
        box=NormalizedRect(x=0.0, y=0.0, w=0.5, h=1.0),
        crop_box=NormalizedRect(x=0.0, y=0.0, w=1.0, h=1.0),
        bubbles=(
            PlannedBubble(
                id="bub_1",
                beat_id="beat_1",
                speaker="Asha",
                kind="speech",
                text="Chalo shuru karte hain!",
                original_text="Chalo shuru karte hain!",
                language="hi-Latn",
                anchor="top_left",
                box=NormalizedRect(x=0.05, y=0.05, w=0.4, h=0.2),
            ),
            PlannedBubble(
                id="bub_2",
                beat_id="beat_1",
                speaker="Rohan",
                kind="speech",
                text="नमस्ते दोस्तों!",
                original_text="नमस्ते दोस्तों!",
                language="hi",
                anchor="top_right",
                box=NormalizedRect(x=0.55, y=0.05, w=0.4, h=0.2),
            ),
        ),
    )
    p2 = PlannedPanel(
        id="panel_2",
        scene_id="scene_1",
        beat_ids=("beat_2",),
        frame_id=None,
        frame_object_key=None,
        alternate_frame_ids=(),
        reading_order=2,
        box=NormalizedRect(x=0.5, y=0.0, w=0.5, h=1.0),
        crop_box=NormalizedRect(x=0.0, y=0.0, w=1.0, h=1.0),
        bubbles=(
            PlannedBubble(
                id="bub_3",
                beat_id="beat_2",
                speaker=None,
                kind="caption",
                text="Next day at मुंबई Central",
                original_text="Next day at मुंबई Central",
                language="hi",
                anchor="bottom_center",
                box=NormalizedRect(x=0.1, y=0.75, w=0.8, h=0.18),
            ),
        ),
    )
    return PagePlanDocument(
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key=f"{WS_ID}/{PRJ_ID}/stories/{JOB_ID}/story.abc123def456.v1.json",
        analysis_key=f"{WS_ID}/{PRJ_ID}/analysis/{JOB_ID}/analysis.abc123def456.v1.json",
        planner_id="heuristic-planner-v1",
        pages=(PlannedPage(page_number=1, layout_id="2-col-split", panels=(p1, p2)),),
    )


def sample_stylized(plan_key: str) -> StylizedPanelsDocument:
    """Build a matching StylizedPanelsDocument for ``sample_page_plan()``."""
    return StylizedPanelsDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        page_plan_key=plan_key,
        cache_key="stylize_cache_001",
        stylizer_id="opencv-stylizer-v1",
        style_preset="comic_ink",
        panels=(
            StylizedPanel(
                panel_id="panel_1",
                page_number=1,
                reading_order=1,
                source_frame_id="frame_1",
                source_frame_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/f1.jpg",
                object_key=f"{WS_ID}/{PRJ_ID}/panels/{JOB_ID}/panel_1.comic_ink.jpg",
                content_type="image/jpeg",
                width=1200,
                height=900,
                size_bytes=48_200,
                crop_box=NormalizedRect(x=0.0, y=0.0, w=1.0, h=1.0),
                style_preset="comic_ink",
                is_placeholder=False,
            ),
            StylizedPanel(
                panel_id="panel_2",
                page_number=1,
                reading_order=2,
                source_frame_id=None,
                source_frame_key=None,
                object_key=f"{WS_ID}/{PRJ_ID}/panels/{JOB_ID}/panel_2.comic_ink.jpg",
                content_type="image/jpeg",
                width=1200,
                height=900,
                size_bytes=12_400,
                crop_box=NormalizedRect(x=0.0, y=0.0, w=1.0, h=1.0),
                style_preset="comic_ink",
                is_placeholder=True,
            ),
        ),
    )


def seed_stage9_inputs(storage: InMemoryStorageAdapter) -> tuple[str, str]:
    """Upload Stage 7 page plan, candidate frame, and Stage 8 stylized manifest."""
    plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.1234567890ab.v1.json"
    stylized_key = f"{WS_ID}/{PRJ_ID}/stylized/{JOB_ID}/stylized.abcdef123456.v1.json"
    frame_key = f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/f1.jpg"
    upload_json(storage, plan_key, page_plan_to_dict(sample_page_plan()))
    upload_json(storage, stylized_key, stylized_panels_to_dict(sample_stylized(plan_key)))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "f1.jpg"
        src.write_bytes(b"\xff\xd8\xff\xd9")
        storage.upload_file(
            bucket=WORKING_BUCKET, object_key=frame_key, src_path=src, content_type="image/jpeg"
        )
    return plan_key, stylized_key


def _assert_rect_schema(rect: dict[str, Any], rect_schema: dict[str, Any]) -> None:
    assert set(rect.keys()) == set(rect_schema["required"])
    assert 0.0 <= rect["x"] <= 1.0 and 0.0 <= rect["y"] <= 1.0
    assert 0.0 < rect["w"] <= 1.0 and 0.0 < rect["h"] <= 1.0


def assert_matches_publication_schema(payload: dict[str, Any]) -> None:
    """Validate payload directly against publication.v1.json bounds and PublicationResponse DTO."""
    defs = PUBLICATION_SCHEMA["$defs"]
    assert set(payload.keys()) == set(PUBLICATION_SCHEMA["required"])
    assert set(payload["page_spec"].keys()) == set(defs["PageSpec"]["required"])
    assert set(payload["typography"].keys()) == set(defs["TypographySpec"]["required"])
    for page in payload["pages"]:
        assert set(page.keys()) == set(defs["PublicationPage"]["required"])
        for panel in page["panels"]:
            assert set(panel.keys()) == set(defs["PublicationPanel"]["required"])
            _assert_rect_schema(panel["box"], defs["NormalizedRect"])
            assert all(isinstance(b, str) and len(b) >= 1 for b in panel["beat_ids"])
            for bubble in panel["bubbles"]:
                assert set(bubble.keys()) == set(defs["PublicationBubble"]["required"])
                _assert_rect_schema(bubble["box"], defs["NormalizedRect"])
                assert isinstance(bubble["language"], str) and len(bubble["language"]) >= 1
    PublicationResponse.model_validate(payload)
