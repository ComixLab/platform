"""Pure layout templates, smart-crop, face-avoiding bubble placement, and text condensation."""

from __future__ import annotations

from packages.adapters.page_planner.layout_constants import (
    ANCHOR_SLOTS,
    BUBBLE_OVERLAP_WEIGHT,
    CONDENSE_STRIP_CHARS,
    CROP_MIN_SPAN,
    CROP_PAD_X,
    CROP_PAD_Y,
    ELLIPSIS,
    EMPTY_LAYOUT_ID,
    FACE_OVERLAP_WEIGHT,
    MAX_GAP_BUDGET,
    MIN_BOX_EDGE,
    MIN_CELL_EDGE,
    NAMED_LAYOUT_ROWS,
    PAGE_MARGIN,
    PANEL_GAP,
    SHOUT_MIN_LETTERS,
    SHOUT_SUFFIX,
    THREE_COLUMNS,
    TWO_COLUMN_MAX_PANELS,
    TWO_COLUMNS,
    WHISPER_PREFIX,
)
from packages.core.domain import (
    BubbleAnchor,
    BubbleKind,
    CandidateFrame,
    FaceBox,
    NormalizedRect,
)
from packages.core.domain.page_plan import DEFAULT_MAX_BUBBLE_CHARS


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
    min_x = min(f.x for f in faces) - CROP_PAD_X
    min_y = min(f.y for f in faces) - CROP_PAD_Y
    max_x = max(f.x + f.w for f in faces) + CROP_PAD_X
    max_y = max(f.y + f.h for f in faces) + CROP_PAD_Y
    return _expand_to_min_span(min_x, min_y, max_x, max_y, min_span=CROP_MIN_SPAN)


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
    best_anchor, best_rect = ANCHOR_SLOTS[0]
    best_cost = float("inf")
    for anchor, rect in ANCHOR_SLOTS:
        face_cost = sum(_rect_overlap(rect, f) for f in faces) * FACE_OVERLAP_WEIGHT
        bubble_cost = sum(_rect_overlap(rect, o) for o in occupied) * BUBBLE_OVERLAP_WEIGHT
        cost = face_cost + bubble_cost
        if cost < best_cost:
            best_cost = cost
            best_anchor, best_rect = anchor, rect
    return best_anchor, best_rect


def _grid_boxes(row_sizes: tuple[int, ...]) -> tuple[NormalizedRect, ...]:
    """Lay out panels in rows of ``row_sizes`` columns; every box stays positive and in-page."""
    rows, max_cols = len(row_sizes), max(row_sizes)
    gap_x = min(PANEL_GAP, MAX_GAP_BUDGET / max_cols)
    gap_y = min(PANEL_GAP, MAX_GAP_BUDGET / rows)
    cell_h = max(MIN_CELL_EDGE, (1.0 - 2 * PAGE_MARGIN - gap_y * (rows - 1)) / rows)
    boxes: list[NormalizedRect] = []
    for row, cols in enumerate(row_sizes):
        cell_w = max(MIN_CELL_EDGE, (1.0 - 2 * PAGE_MARGIN - gap_x * (cols - 1)) / cols)
        y = _clamp01(PAGE_MARGIN + row * (cell_h + gap_y))
        for col in range(cols):
            x = _clamp01(PAGE_MARGIN + col * (cell_w + gap_x))
            w = max(MIN_BOX_EDGE, _clamp01(min(cell_w, 1.0 - x)))
            h = max(MIN_BOX_EDGE, _clamp01(min(cell_h, 1.0 - y)))
            boxes.append(NormalizedRect(x, y, w, h))
    return tuple(boxes)


def page_layout(panel_count: int) -> tuple[str, tuple[NormalizedRect, ...]]:
    """Return a layout template ID and normalized panel boxes for ``panel_count``."""
    if panel_count <= 0:
        return (EMPTY_LAYOUT_ID, ())
    if panel_count in NAMED_LAYOUT_ROWS:
        layout_id, row_sizes = NAMED_LAYOUT_ROWS[panel_count]
        return (layout_id, _grid_boxes(row_sizes))
    cols = TWO_COLUMNS if panel_count <= TWO_COLUMN_MAX_PANELS else THREE_COLUMNS
    full_rows, remainder = divmod(panel_count, cols)
    row_sizes = (cols,) * full_rows + ((remainder,) if remainder else ())
    return (f"grid_{cols}x{len(row_sizes)}_{panel_count}", _grid_boxes(row_sizes))


def classify_bubble_kind(speaker: str | None, text: str) -> BubbleKind:
    """Classify a beat's dialogue into a comic bubble kind."""
    if speaker is None:
        return "caption"
    stripped = text.strip()
    if not stripped:
        return "speech"
    if (stripped.startswith("(") and stripped.endswith(")")) or stripped.startswith(WHISPER_PREFIX):
        return "whisper"
    letters = [ch for ch in stripped if ch.isalpha()]
    all_caps = len(letters) >= SHOUT_MIN_LETTERS and all(ch.isupper() for ch in letters)
    if stripped.endswith(SHOUT_SUFFIX) or all_caps:
        return "shout"
    return "speech"


def condense_dialogue(text: str, *, max_chars: int = DEFAULT_MAX_BUBBLE_CHARS) -> str:
    """Condense dialogue to fit a comic bubble while preserving word boundaries."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    budget = max(1, max_chars - 1)
    cut = cleaned[:budget]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    cut = cut.rstrip(CONDENSE_STRIP_CHARS)
    return f"{cut or cleaned[:budget]}{ELLIPSIS}"
