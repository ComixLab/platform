"""Beat selection, page partitioning, and panel assembly for Stage 7 PagePlannerPort."""

from __future__ import annotations

import math
from dataclasses import dataclass

from packages.adapters.page_planner.layout import (
    classify_bubble_kind,
    compute_crop_box,
    condense_dialogue,
    normalize_face_boxes,
    page_layout,
    place_bubble,
)
from packages.core.domain import (
    CandidateFrame,
    MediaAnalysisDocument,
    NormalizedRect,
    PlannedBubble,
    PlannedPage,
    PlannedPanel,
    StoryBeat,
    StoryDocument,
    StoryTimeRange,
)


@dataclass(frozen=True)
class BeatEntry:
    """Flattened story beat paired with its scene importance and must_include flag."""

    scene_id: str
    scene_importance: float
    must_include: bool
    chron_index: int
    beat: StoryBeat


def _overlaps_any(start_ms: int, end_ms: int, ranges: tuple[StoryTimeRange, ...]) -> bool:
    return any(start_ms <= r.end_ms and end_ms >= r.start_ms for r in ranges)


def flatten_beats(story: StoryDocument) -> list[BeatEntry]:
    """Flatten all scenes' beats in chronological story order with signal flags."""
    entries: list[BeatEntry] = []
    idx = 0
    for scene in story.scenes:
        for beat in scene.beats:
            must_inc = _overlaps_any(beat.start_ms, beat.end_ms, story.signals.must_include)
            entries.append(BeatEntry(scene.id, scene.importance, must_inc, idx, beat))
            idx += 1
    return entries


def select_beats(
    entries: list[BeatEntry], *, target_pages: int | None, max_panels_per_page: int
) -> list[BeatEntry]:
    """Select beats up to page capacity, always preserving all must_include beats."""
    if not entries or target_pages is None:
        return entries
    capacity = max(1, target_pages * max_panels_per_page)
    if len(entries) <= capacity:
        return entries
    pinned = [e for e in entries if e.must_include]
    optional = sorted(
        (e for e in entries if not e.must_include),
        key=lambda e: (-e.scene_importance, -e.beat.confidence, e.chron_index),
    )
    chosen = pinned + optional[: max(0, capacity - len(pinned))]
    chosen.sort(key=lambda e: e.chron_index)
    return chosen


def partition_pages(
    entries: list[BeatEntry], *, target_pages: int | None, max_panels_per_page: int
) -> list[list[BeatEntry]]:
    """Distribute selected beats evenly across pages without creating empty pages."""
    if not entries:
        return []
    min_pages = math.ceil(len(entries) / max_panels_per_page)
    page_count = min(len(entries), max(min_pages, target_pages)) if target_pages else min_pages
    base, extra = divmod(len(entries), page_count)
    pages: list[list[BeatEntry]] = []
    cursor = 0
    for idx in range(page_count):
        size = base + (1 if idx < extra else 0)
        pages.append(entries[cursor : cursor + size])
        cursor += size
    return pages


def _resolve_frame(
    beat: StoryBeat,
    frames_by_id: dict[str, CandidateFrame],
    all_frames: tuple[CandidateFrame, ...],
) -> tuple[CandidateFrame | None, tuple[str, ...]]:
    valid = [fid for fid in beat.candidate_frames if fid in frames_by_id]
    if valid:
        return frames_by_id[valid[0]], tuple(valid[1:])
    if not all_frames:
        return None, ()
    mid_ms = (beat.start_ms + beat.end_ms) // 2
    return min(all_frames, key=lambda f: abs(f.timestamp_ms - mid_ms)), ()


def _build_bubbles(
    beat: StoryBeat,
    *,
    panel_idx: int,
    faces: tuple[NormalizedRect, ...],
    max_bubble_chars: int,
) -> tuple[PlannedBubble, ...]:
    if not beat.original_text.strip():
        return ()
    anchor, bubble_box = place_bubble(faces, [])
    return (
        PlannedBubble(
            id=f"bubble_{panel_idx:03d}_1",
            beat_id=beat.id,
            speaker=beat.speaker,
            kind=classify_bubble_kind(beat.speaker, beat.original_text),
            text=condense_dialogue(beat.original_text, max_chars=max_bubble_chars),
            original_text=beat.original_text,
            language=beat.language,
            anchor=anchor,
            box=bubble_box,
        ),
    )


def _build_panel(
    entry: BeatEntry,
    *,
    panel_idx: int,
    box: NormalizedRect,
    frames_by_id: dict[str, CandidateFrame],
    all_frames: tuple[CandidateFrame, ...],
    max_bubble_chars: int,
) -> PlannedPanel:
    frame, alternates = _resolve_frame(entry.beat, frames_by_id, all_frames)
    faces = normalize_face_boxes(frame)
    bubbles = _build_bubbles(
        entry.beat, panel_idx=panel_idx, faces=faces, max_bubble_chars=max_bubble_chars
    )
    return PlannedPanel(
        id=f"panel_{panel_idx:03d}",
        scene_id=entry.scene_id,
        beat_ids=(entry.beat.id,),
        frame_id=frame.frame_id if frame is not None else None,
        frame_object_key=frame.object_key if frame is not None else None,
        alternate_frame_ids=alternates,
        reading_order=panel_idx,
        box=box,
        crop_box=compute_crop_box(frame),
        bubbles=bubbles,
    )


def assemble_pages(
    groups: list[list[BeatEntry]], analysis: MediaAnalysisDocument, *, max_bubble_chars: int
) -> tuple[PlannedPage, ...]:
    """Turn grouped beat lists into PlannedPage records with layout boxes and bubbles."""
    frames_by_id = {f.frame_id: f for f in analysis.frames}
    pages: list[PlannedPage] = []
    panel_idx = 0
    for page_num, group in enumerate(groups, start=1):
        layout_id, boxes = page_layout(len(group))
        panels = [
            _build_panel(
                entry,
                panel_idx=(panel_idx := panel_idx + 1),
                box=box,
                frames_by_id=frames_by_id,
                all_frames=analysis.frames,
                max_bubble_chars=max_bubble_chars,
            )
            for entry, box in zip(group, boxes, strict=True)
        ]
        pages.append(PlannedPage(page_number=page_num, layout_id=layout_id, panels=tuple(panels)))
    return tuple(pages)
