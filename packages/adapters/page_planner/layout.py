"""Pure layout templates, smart-crop, face-avoiding bubble placement, and text condensation."""

from __future__ import annotations

import math

from packages.core.domain import (
    BubbleAnchor,
    BubbleKind,
    CandidateFrame,
    FaceBox,
    NormalizedRect,
)

_ANCHOR_SLOTS: tuple[tuple[BubbleAnchor, NormalizedRect], ...] = (
    ("top_left", NormalizedRect(0.04, 0.04, 0.44, 0.22)),
    ("top_right", NormalizedRect(0.52, 0.04, 0.44, 0.22)),
    ("bottom_left", NormalizedRect(0.04, 0.74, 0.44, 0.22)),
    ("bottom_right", NormalizedRect(0.52, 0.74, 0.44, 0.22)),
    ("top_center", NormalizedRect(0.12, 0.04, 0.76, 0.20)),
    ("bottom_center", NormalizedRect(0.12, 0.76, 0.76, 0.20)),
)

_NAMED_LAYOUTS: dict[int, tuple[str, tuple[NormalizedRect, ...]]] = {
    1: ("splash_1", (NormalizedRect(0.03, 0.03, 0.94, 0.94),)),
    2: (
        "two_stack_2",
        (
            NormalizedRect(0.03, 0.03, 0.94, 0.455),
            NormalizedRect(0.03, 0.515, 0.94, 0.455),
        ),
    ),
    3: (
        "three_tier_3",
        (
            NormalizedRect(0.03, 0.03, 0.94, 0.455),
            NormalizedRect(0.03, 0.515, 0.455, 0.455),
            NormalizedRect(0.515, 0.515, 0.455, 0.455),
        ),
    ),
    4: (
        "grid_2x2_4",
        (
            NormalizedRect(0.03, 0.03, 0.455, 0.455),
            NormalizedRect(0.515, 0.03, 0.455, 0.455),
            NormalizedRect(0.03, 0.515, 0.455, 0.455),
            NormalizedRect(0.515, 0.515, 0.455, 0.455),
        ),
    ),
    5: (
        "asym_5",
        (
            NormalizedRect(0.03, 0.03, 0.455, 0.455),
            NormalizedRect(0.515, 0.03, 0.455, 0.455),
            NormalizedRect(0.03, 0.515, 0.293, 0.455),
            NormalizedRect(0.353, 0.515, 0.294, 0.455),
            NormalizedRect(0.677, 0.515, 0.293, 0.455),
        ),
    ),
    6: (
        "grid_2x3_6",
        (
            NormalizedRect(0.03, 0.03, 0.455, 0.293),
            NormalizedRect(0.515, 0.03, 0.455, 0.293),
            NormalizedRect(0.03, 0.353, 0.455, 0.294),
            NormalizedRect(0.515, 0.353, 0.455, 0.294),
            NormalizedRect(0.03, 0.677, 0.455, 0.293),
            NormalizedRect(0.515, 0.677, 0.455, 0.293),
        ),
    ),
}


def _clamp01(value: float) -> float:
    return round(min(1.0, max(0.0, value)), 4)


def _rect_overlap(a: NormalizedRect, b: NormalizedRect) -> float:
    x_overlap = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    y_overlap = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    return x_overlap * y_overlap


def normalize_face_boxes(frame: CandidateFrame | None) -> tuple[NormalizedRect, ...]:
    """Normalize frame face boxes (pixel or [0, 1]) into clamped [0, 1] rects."""
    if frame is None or not frame.faces:
        return ()
    return tuple(_normalize_one_face(face, frame.width, frame.height) for face in frame.faces)


def _normalize_one_face(face: FaceBox, width: int, height: int) -> NormalizedRect:
    is_pixel = max(face.x, face.y, face.w, face.h) > 1.0
    if is_pixel and width > 0 and height > 0:
        x, y, w, h = face.x / width, face.y / height, face.w / width, face.h / height
    else:
        x, y, w, h = face.x, face.y, face.w, face.h
    nx = _clamp01(x)
    ny = _clamp01(y)
    nw = _clamp01(min(w, 1.0 - nx))
    nh = _clamp01(min(h, 1.0 - ny))
    return NormalizedRect(nx, ny, nw, nh)


def compute_crop_box(frame: CandidateFrame | None) -> NormalizedRect:
    """Compute a face-preserving smart-crop rectangle in normalized frame space."""
    faces = normalize_face_boxes(frame)
    if not faces:
        return NormalizedRect(0.0, 0.0, 1.0, 1.0)
    min_x = min(f.x for f in faces) - 0.18
    min_y = min(f.y for f in faces) - 0.22
    max_x = max(f.x + f.w for f in faces) + 0.18
    max_y = max(f.y + f.h for f in faces) + 0.22
    return _expand_to_min_span(min_x, min_y, max_x, max_y, min_span=0.55)


def _expand_to_min_span(
    min_x: float, min_y: float, max_x: float, max_y: float, *, min_span: float
) -> NormalizedRect:
    cx, cy = (min_x + max_x) / 2.0, (min_y + max_y) / 2.0
    w = min(1.0, max(max_x - min_x, min_span))
    h = min(1.0, max(max_y - min_y, min_span))
    x = min(max(0.0, cx - w / 2.0), 1.0 - w)
    y = min(max(0.0, cy - h / 2.0), 1.0 - h)
    return NormalizedRect(_clamp01(x), _clamp01(y), _clamp01(w), _clamp01(h))


def place_bubble(
    faces: tuple[NormalizedRect, ...],
    occupied: list[NormalizedRect],
) -> tuple[BubbleAnchor, NormalizedRect]:
    """Choose the bubble anchor minimizing overlap with faces and prior bubbles."""
    best_anchor, best_rect = _ANCHOR_SLOTS[0]
    best_cost = float("inf")
    for anchor, rect in _ANCHOR_SLOTS:
        face_cost = sum(_rect_overlap(rect, f) for f in faces) * 10.0
        bubble_cost = sum(_rect_overlap(rect, o) for o in occupied) * 5.0
        cost = face_cost + bubble_cost
        if cost < best_cost:
            best_cost = cost
            best_anchor, best_rect = anchor, rect
    return best_anchor, best_rect


def page_layout(panel_count: int) -> tuple[str, tuple[NormalizedRect, ...]]:
    """Return a layout template ID and normalized panel boxes for ``panel_count``."""
    if panel_count <= 0:
        return ("empty_0", ())
    if panel_count in _NAMED_LAYOUTS:
        return _NAMED_LAYOUTS[panel_count]
    cols = 2 if panel_count <= 8 else 3
    rows = math.ceil(panel_count / cols)
    margin = 0.03
    gap_x = min(0.025, 0.25 / max(1, cols))
    gap_y = min(0.025, 0.25 / max(1, rows))
    cell_w = max(0.005, (1.0 - 2 * margin - gap_x * (cols - 1)) / cols)
    cell_h = max(0.005, (1.0 - 2 * margin - gap_y * (rows - 1)) / rows)
    boxes: list[NormalizedRect] = []
    for idx in range(panel_count):
        row, col = divmod(idx, cols)
        x = _clamp01(margin + col * (cell_w + gap_x))
        y = _clamp01(margin + row * (cell_h + gap_y))
        w = _clamp01(min(cell_w, 1.0 - x))
        h = _clamp01(min(cell_h, 1.0 - y))
        boxes.append(NormalizedRect(x, y, max(0.001, w), max(0.001, h)))
    return (f"grid_{cols}x{rows}_{panel_count}", tuple(boxes))


def classify_bubble_kind(speaker: str | None, text: str) -> BubbleKind:
    """Classify a beat's dialogue into a comic bubble kind."""
    if speaker is None:
        return "caption"
    stripped = text.strip()
    if not stripped:
        return "speech"
    if (stripped.startswith("(") and stripped.endswith(")")) or stripped.startswith("..."):
        return "whisper"
    letters = [ch for ch in stripped if ch.isalpha()]
    if stripped.endswith("!") or (len(letters) >= 3 and all(ch.isupper() for ch in letters)):
        return "shout"
    return "speech"


def condense_dialogue(text: str, *, max_chars: int = 120) -> str:
    """Condense dialogue to fit a comic bubble while preserving word boundaries."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    budget = max(1, max_chars - 1)
    cut = cleaned[:budget]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(" ,;:-")
    return f"{cut or cleaned[:budget]}…"
