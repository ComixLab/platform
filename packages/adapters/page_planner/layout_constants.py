"""Named tunables for Stage 7 layout, smart-crop and bubble placement (no logic here)."""

from __future__ import annotations

from packages.core.domain import PAGE_MARGIN_RATIO, PANEL_GAP_RATIO, BubbleAnchor, NormalizedRect

# Page grid: outer margin and gutter between panels, in normalized page units.
PAGE_MARGIN = PAGE_MARGIN_RATIO
PANEL_GAP = PANEL_GAP_RATIO
# Gutters shrink so that all gaps in one direction never use more than this share of the page.
MAX_GAP_BUDGET = 0.25
# Smallest panel edge emitted. Gutters are budgeted (MAX_GAP_BUDGET), so cells never need a
# larger floor that would push rows past the page bottom.
MIN_BOX_EDGE = 0.001
# Pages up to this many panels use two columns; larger pages use three.
TWO_COLUMN_MAX_PANELS = 8
TWO_COLUMNS = 2
THREE_COLUMNS = 3

# Named templates: panel count -> (layout id, panels per row, top to bottom).
NAMED_LAYOUT_ROWS: dict[int, tuple[str, tuple[int, ...]]] = {
    1: ("splash_1", (1,)),
    2: ("two_stack_2", (1, 1)),
    3: ("three_tier_3", (1, 2)),
    4: ("grid_2x2_4", (2, 2)),
    5: ("asym_5", (2, 3)),
    6: ("grid_2x3_6", (2, 2, 2)),
}
EMPTY_LAYOUT_ID = "empty_0"

# Smart crop: padding around the union of face boxes and the smallest crop edge allowed.
CROP_PAD_X = 0.18
CROP_PAD_Y = 0.22
CROP_MIN_SPAN = 0.55

# Bubble placement: candidate anchors, and how strongly each overlap kind is penalized.
FACE_OVERLAP_WEIGHT = 10.0
BUBBLE_OVERLAP_WEIGHT = 5.0
_SLOT_W = 0.44
_SLOT_H = 0.22
_WIDE_SLOT_W = 0.76
ANCHOR_SLOTS: tuple[tuple[BubbleAnchor, NormalizedRect], ...] = (
    ("top_left", NormalizedRect(0.04, 0.04, _SLOT_W, _SLOT_H)),
    ("top_right", NormalizedRect(0.52, 0.04, _SLOT_W, _SLOT_H)),
    ("bottom_left", NormalizedRect(0.04, 0.74, _SLOT_W, _SLOT_H)),
    ("bottom_right", NormalizedRect(0.52, 0.74, _SLOT_W, _SLOT_H)),
    ("top_center", NormalizedRect(0.12, 0.04, _WIDE_SLOT_W, 0.20)),
    ("bottom_center", NormalizedRect(0.12, 0.76, _WIDE_SLOT_W, 0.20)),
)

# Bubble kind heuristics.
WHISPER_PREFIX = "..."
SHOUT_SUFFIX = "!"
SHOUT_MIN_LETTERS = 3
CONDENSE_STRIP_CHARS = " ,;:-"
ELLIPSIS = "…"
