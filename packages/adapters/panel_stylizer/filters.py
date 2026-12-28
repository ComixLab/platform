"""Smart-crop geometry and OpenCV comic filter presets for Stage 8 stylization."""

from __future__ import annotations

from typing import Any

from packages.core.domain import NormalizedRect, StylePreset
from packages.core.errors import PanelStylizationError

PLACEHOLDER_WIDTH = 960
PLACEHOLDER_HEIGHT = 720


def crop_pixel_bounds(
    width: int,
    height: int,
    crop_box: NormalizedRect,
) -> tuple[int, int, int, int]:
    """Convert a normalized crop box into clamped pixel coordinates (x1, y1, x2, y2).

    Always yields at least a 1x1 non-empty rectangle inside ``[0, width] x [0, height]``.
    """
    if width < 1 or height < 1:
        raise PanelStylizationError(f"Invalid source frame dimensions: {width}x{height}")
    x1 = max(0, min(width - 1, round(crop_box.x * width)))
    y1 = max(0, min(height - 1, round(crop_box.y * height)))
    x2 = max(x1 + 1, min(width, round((crop_box.x + crop_box.w) * width)))
    y2 = max(y1 + 1, min(height, round((crop_box.y + crop_box.h) * height)))
    return x1, y1, x2, y2


def bounded_dimensions(width: int, height: int, max_dimension: int) -> tuple[int, int]:
    """Scale ``(width, height)`` proportionally so neither side exceeds ``max_dimension``."""
    if max_dimension < 1:
        raise PanelStylizationError(f"Invalid max_dimension: {max_dimension}")
    longest = max(width, height)
    if longest <= max_dimension:
        return width, height
    scale = max_dimension / float(longest)
    return max(1, round(width * scale)), max(1, round(height * scale))


def resize_bounded(cv2: Any, image: Any, max_dimension: int) -> Any:
    """Downscale ``image`` when its longest edge exceeds ``max_dimension``."""
    h, w = int(image.shape[0]), int(image.shape[1])
    target_w, target_h = bounded_dimensions(w, h, max_dimension)
    if target_w == w and target_h == h:
        return image
    return cv2.resize(image, (target_w, target_h), interpolation=cv2.INTER_AREA)


def apply_comic_ink(cv2: Any, image: Any) -> Any:
    """Apply cel-shaded bilateral smoothing with crisp adaptive-threshold ink outlines."""
    smooth = cv2.bilateralFilter(image, d=7, sigmaColor=75, sigmaSpace=75)
    smooth = cv2.bilateralFilter(smooth, d=7, sigmaColor=75, sigmaSpace=75)
    quantized = ((smooth // 32) * 32 + 16).astype(image.dtype)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blurred = cv2.medianBlur(gray, 5)
    edges = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY,
        blockSize=9,
        C=4,
    )
    edges_bgr = cv2.cvtColor(edges, cv2.COLOR_GRAY2BGR)
    return cv2.bitwise_and(quantized, edges_bgr)


def apply_halftone_pop(cv2: Any, image: Any) -> Any:
    """Apply vivid pop-art posterization with crisp ink edges."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    h_ch, s_ch, v_ch = cv2.split(hsv)
    s_boost = cv2.convertScaleAbs(s_ch, alpha=1.35, beta=12)
    vivid = cv2.cvtColor(cv2.merge((h_ch, s_boost, v_ch)), cv2.COLOR_HSV2BGR)
    poster = ((vivid.astype("int16") // 48) * 48 + 24).clip(0, 255).astype(image.dtype)
    gray = cv2.cvtColor(vivid, cv2.COLOR_BGR2GRAY)
    canny = cv2.Canny(gray, 90, 180)
    inv_edges = cv2.bitwise_not(canny)
    edges_bgr = cv2.cvtColor(inv_edges, cv2.COLOR_GRAY2BGR)
    return cv2.bitwise_and(poster, edges_bgr)


def apply_style_filter(cv2: Any, image: Any, style_preset: StylePreset) -> Any:
    """Dispatch to the requested comic filter preset."""
    if style_preset == "comic_ink":
        return apply_comic_ink(cv2, image)
    if style_preset == "halftone_pop":
        return apply_halftone_pop(cv2, image)
    if style_preset == "clean":
        return image
    raise PanelStylizationError(f"Unsupported style_preset: {style_preset}")


def make_placeholder_canvas(
    np_mod: Any, *, width: int = PLACEHOLDER_WIDTH, height: int = PLACEHOLDER_HEIGHT
) -> Any:
    """Create a neutral light-paper BGR canvas when a panel has no source frame."""
    canvas = np_mod.full((height, width, 3), 244, dtype=np_mod.uint8)
    border = max(4, min(width, height) // 80)
    canvas[:border, :] = 32
    canvas[-border:, :] = 32
    canvas[:, :border] = 32
    canvas[:, -border:] = 32
    return canvas
