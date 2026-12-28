"""Shared fixtures and schema validator for Stage 8 (comixlab.media.stylize) unit tests."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from apps.api.stylized_panels_dto import StylizedPanelsResponse
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.core.domain import (
    NormalizedRect,
    PagePlanDocument,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    page_plan_to_dict,
)

WS_ID = "ws_test"
PRJ_ID = "prj_test"
JOB_ID = "job_stage8"
STORY_BUCKET = "cxl-story-documents-dev"
WORKING_BUCKET = "cxl-working-media-dev"
PANEL_BUCKET = "cxl-panel-assets-dev"

_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "packages" / "schemas" / "stylized_panels.v1.json"
)
STYLIZED_PANELS_SCHEMA = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))

# Minimal valid 1x1 JPEG bytes for seeding candidate frames in InMemoryStorageAdapter.
SAMPLE_JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00\x03\x02\x02\x03\x02\x02\x03\x03\x03\x03\x04\x03\x03"
    b"\x04\x05\x08\x05\x05\x04\x04\x05\n\x07\x07\x06\x08\x0c\n\x0c\x0c\x0b"
    b"\n\x0b\x0b\r\x0e\x12\x10\r\x0e\x11\x0e\x0b\x0b\x10\x16\x10\x11\x13\x14"
    b"\x15\x15\x15\x0c\x0f\x17\x18\x16\x14\x18\x12\x14\x15\x14\xff\xc0\x00\x0b"
    b"\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x14\x00\x01\x00\x00"
    b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\t\xff\xc4\x00\x14"
    b"\x10\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
)


def assert_matches_stylized_schema(payload: dict[str, Any]) -> None:
    """Validate payload keys against stylized_panels.v1.json and StylizedPanelsResponse."""
    assert set(payload.keys()) == set(STYLIZED_PANELS_SCHEMA["required"])
    panel_req = set(STYLIZED_PANELS_SCHEMA["properties"]["panels"]["items"]["required"])
    for panel in payload["panels"]:
        assert set(panel.keys()) == panel_req
    StylizedPanelsResponse.model_validate(payload)


def upload_bytes(
    storage: InMemoryStorageAdapter,
    *,
    bucket: str,
    key: str,
    data: bytes,
    content_type: str,
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "blob"
        src.write_bytes(data)
        storage.upload_file(bucket=bucket, object_key=key, src_path=src, content_type=content_type)


def upload_json(
    storage: InMemoryStorageAdapter,
    key: str,
    payload: dict[str, Any],
    *,
    bucket: str = STORY_BUCKET,
) -> None:
    upload_bytes(
        storage,
        bucket=bucket,
        key=key,
        data=json.dumps(payload).encode("utf-8"),
        content_type="application/json",
    )


def _framed_panel() -> PlannedPanel:
    frame_key = f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0001.jpg"
    bubble = PlannedBubble(
        id="bub_1", beat_id="beat_1", speaker="char_1", kind="speech",
        text="Hello!", original_text="Hello!", language="en",
        anchor="top_left", box=NormalizedRect(0.05, 0.05, 0.4, 0.2),
    )
    return PlannedPanel(
        id="p1_1", scene_id="scene_1", beat_ids=("beat_1",),
        frame_id="frame_0001", frame_object_key=frame_key, alternate_frame_ids=(),
        reading_order=1, box=NormalizedRect(0.0, 0.0, 1.0, 0.5),
        crop_box=NormalizedRect(0.1, 0.1, 0.8, 0.8), bubbles=(bubble,),
    )


def _placeholder_panel() -> PlannedPanel:
    return PlannedPanel(
        id="p1_2", scene_id="scene_1", beat_ids=("beat_2",),
        frame_id=None, frame_object_key=None, alternate_frame_ids=(),
        reading_order=2, box=NormalizedRect(0.0, 0.5, 1.0, 0.5),
        crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0), bubbles=(),
    )


def sample_page_plan(*, include_placeholder: bool = True) -> PagePlanDocument:
    panels = (_framed_panel(), _placeholder_panel()) if include_placeholder else (_framed_panel(),)
    return PagePlanDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        story_key=f"{WS_ID}/{PRJ_ID}/stories/{JOB_ID}/story.1234567890ab.v1.json",
        analysis_key=f"{WS_ID}/{PRJ_ID}/analysis/{JOB_ID}/analysis.1234567890ab.v1.json",
        planner_id="heuristic",
        reading_direction="ltr",
        target_pages=1,
        pages=(PlannedPage(page_number=1, layout_id="2x1_split", panels=panels),),
    )


def seed_stage8_inputs(
    storage: InMemoryStorageAdapter, *, include_placeholder: bool = True
) -> tuple[str, str]:
    """Upload a valid Stage 7 page plan and its candidate frame; return (plan_key, frame_key)."""
    plan = sample_page_plan(include_placeholder=include_placeholder)
    plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/page_plan.1234567890ab.v1.json"
    frame_key = f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/frame_0001.jpg"
    upload_json(storage, plan_key, page_plan_to_dict(plan))
    upload_bytes(
        storage,
        bucket=WORKING_BUCKET,
        key=frame_key,
        data=SAMPLE_JPEG,
        content_type="image/jpeg",
    )
    return plan_key, frame_key
