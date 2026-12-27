"""Shared test fixtures and schema validation helpers for Stage 7 plan-pages tests."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from apps.api.page_plan_dto import PagePlanResponse
from packages.adapters.in_memory import InMemoryStorageAdapter
from packages.core.domain import (
    CandidateFrame,
    ConfirmedCharacter,
    FaceBox,
    MediaAnalysisDocument,
    ShotBoundary,
    StoryBeat,
    StoryDocument,
    StoryScene,
    StorySignals,
    StorySource,
    StoryTimeRange,
    story_document_to_dict,
)

WS_ID = "ws_test"
PRJ_ID = "prj_test"
JOB_ID = "job_stage7"
STORY_BUCKET = "cxl-story-documents-dev"
SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "packages" / "schemas" / "page_plan.v1.json"
)

_SAMPLE_TEXTS = (
    "We finally made it!",
    (
        "हम आखिरकार स्टेशन पहुँच गए और बारिश शुरू होने से पहले आखिरी ट्रेन पकड़नी है "
        "वरना आज की पूरी यात्रा बेकार हो जाएगी yaar jaldi chalo!"
    ),
    "(quietly checking the map)",
    "The evening train pulled into the misty platform.",
    "HOLD ON!",
    "Next stop is Delhi Junction.",
    "Let's grab chai before boarding.",
    "All aboard!",
)


def assert_matches_page_plan_schema(payload: dict[str, Any]) -> None:
    """Validate payload keys against page_plan.v1.json and Pydantic PagePlanResponse."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert set(payload.keys()) == set(schema["required"])
    page_props = schema["properties"]["pages"]["items"]
    panel_props = page_props["properties"]["panels"]["items"]
    bubble_req = set(panel_props["properties"]["bubbles"]["items"]["required"])
    for page in payload["pages"]:
        assert set(page.keys()) == set(page_props["required"])
        for panel in page["panels"]:
            assert set(panel.keys()) == set(panel_props["required"])
            assert all(isinstance(bid, str) and len(bid) >= 1 for bid in panel["beat_ids"])
            for bubble in panel["bubbles"]:
                assert set(bubble.keys()) == bubble_req
    PagePlanResponse.model_validate(payload)


def _make_frame(
    idx: int, ts_ms: int, shot: str, sharpness: float, faces: tuple[FaceBox, ...]
) -> CandidateFrame:
    fid = f"frame_{idx:04d}"
    return CandidateFrame(
        frame_id=fid,
        timestamp_ms=ts_ms,
        shot_id=shot,
        object_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/frames/{fid}.jpg",
        sharpness_score=sharpness,
        width=1280,
        height=720,
        faces=faces,
    )


def sample_analysis() -> MediaAnalysisDocument:
    """Build a 4-frame MediaAnalysisDocument with normalized and pixel-space faces."""
    frames = (
        _make_frame(1, 1_500, "shot_001", 140.0, (FaceBox(0.05, 0.05, 0.35, 0.35, 0.96),)),
        _make_frame(2, 5_000, "shot_001", 120.0, (FaceBox(640.0, 100.0, 320.0, 240.0, 0.91),)),
        _make_frame(3, 12_000, "shot_002", 165.0, ()),
        _make_frame(4, 17_000, "shot_002", 110.0, ()),
    )
    return MediaAnalysisDocument(
        schema_version="1.0",
        job_id=JOB_ID,
        workspace_id=WS_ID,
        project_id=PRJ_ID,
        working_copy_key=f"{WS_ID}/{PRJ_ID}/working/{JOB_ID}/video_normalized.mp4",
        cache_key="cache-a",
        analyzer_id="opencv:yunet",
        duration_ms=20_000,
        shots=(
            ShotBoundary("shot_001", 0, 10_000, ("frame_0001", "frame_0002")),
            ShotBoundary("shot_002", 10_000, 20_000, ("frame_0003", "frame_0004")),
        ),
        frames=frames,
    )


def _sample_beats(beat_count: int) -> tuple[StoryBeat, ...]:
    beats: list[StoryBeat] = []
    for idx in range(beat_count):
        start_ms = idx * 2_500
        beats.append(
            StoryBeat(
                id=f"beat_{idx + 1:03d}",
                start_ms=start_ms,
                end_ms=start_ms + 2_000,
                speaker=None if idx == 3 else f"char_{(idx % 2) + 1}",
                original_text=_SAMPLE_TEXTS[idx % len(_SAMPLE_TEXTS)],
                language="hi" if idx == 1 else "en",
                confidence=0.92,
                candidate_frames=(f"frame_{(idx % 4) + 1:04d}", "frame_0004") if idx < 4 else (),
            )
        )
    return tuple(beats)


def sample_story(beat_count: int = 4, *, pin_all: bool = False) -> StoryDocument:
    """Build a 2-scene StoryDocument with English, Hindi/Hinglish, shout, whisper, and caption."""
    beats = _sample_beats(beat_count)
    mid = max(1, len(beats) // 2)
    must_inc = (
        (StoryTimeRange(0, 20_000, "keep all"),)
        if pin_all
        else (StoryTimeRange(15_000, 19_500, "finale"),)
    )
    return StoryDocument(
        source=StorySource(id=JOB_ID, duration_ms=20_000),
        characters=(
            ConfirmedCharacter("char_1", "Asha", ("Ash",)),
            ConfirmedCharacter("char_2", "Rohan", ()),
        ),
        signals=StorySignals(must_include=must_inc, must_exclude=()),
        scenes=(
            StoryScene("scene_001", "Arrival at station", 0.95, "High opening", beats[:mid]),
            StoryScene("scene_002", "Boarding train", 0.60, "Follow-up", beats[mid:]),
        ),
    )


def upload_json(storage: InMemoryStorageAdapter, key: str, doc: dict[str, Any]) -> None:
    """Upload a JSON dict into the story bucket at ``key``."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "doc.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        storage.upload_file(
            bucket=STORY_BUCKET, object_key=key, src_path=path, content_type="application/json"
        )


def _analysis_to_dict(analysis: MediaAnalysisDocument) -> dict[str, Any]:
    return {
        "schema_version": analysis.schema_version,
        "job_id": analysis.job_id,
        "workspace_id": analysis.workspace_id,
        "project_id": analysis.project_id,
        "working_copy_key": analysis.working_copy_key,
        "cache_key": analysis.cache_key,
        "analyzer_id": analysis.analyzer_id,
        "duration_ms": analysis.duration_ms,
        "shots": [
            {
                "shot_id": s.shot_id,
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "candidate_frame_ids": list(s.candidate_frame_ids),
            }
            for s in analysis.shots
        ],
        "frames": [
            {
                "frame_id": f.frame_id,
                "timestamp_ms": f.timestamp_ms,
                "shot_id": f.shot_id,
                "object_key": f.object_key,
                "sharpness_score": f.sharpness_score,
                "width": f.width,
                "height": f.height,
                "faces": [
                    {"x": b.x, "y": b.y, "w": b.w, "h": b.h, "confidence": b.confidence}
                    for b in f.faces
                ],
                "has_text_overlay": f.has_text_overlay,
            }
            for f in analysis.frames
        ],
    }


def seed_stage7_inputs(storage: InMemoryStorageAdapter, *, beat_count: int = 4) -> tuple[str, str]:
    """Upload StoryDocument and MediaAnalysisDocument fixtures; return (story_key, analysis_key)."""
    story_key = f"{WS_ID}/{PRJ_ID}/stories/{JOB_ID}/story.abcdef123456.v1.json"
    analysis_key = f"{WS_ID}/{PRJ_ID}/analysis/{JOB_ID}/analysis.v1.json"
    upload_json(storage, story_key, story_document_to_dict(sample_story(beat_count=beat_count)))
    upload_json(storage, analysis_key, _analysis_to_dict(sample_analysis()))
    return story_key, analysis_key
