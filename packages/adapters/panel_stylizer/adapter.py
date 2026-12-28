"""Stage 8 PanelStylizerPort adapters: OpenCVPanelStylizer and StubPanelStylizer."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Literal

from packages.adapters.panel_stylizer.filters import (
    apply_style_filter,
    crop_pixel_bounds,
    make_placeholder_canvas,
    resize_bounded,
)
from packages.core.domain import NormalizedRect, StylePreset, StylizedPanelAsset
from packages.core.errors import PanelStylizationError, PermanentStageError
from packages.core.ports import PanelStylizerPort

StylizerBackend = Literal["opencv", "stub"]

# Minimal valid 1x1 JPEG byte sequence used by StubPanelStylizer without OpenCV.
_STUB_JPEG_BYTES = bytes(
    [
        0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0x00, 0x01,
        0x01, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00, 0xFF, 0xDB, 0x00, 0x43,
        0x00, 0x03, 0x02, 0x02, 0x03, 0x02, 0x02, 0x03, 0x03, 0x03, 0x03, 0x04,
        0x03, 0x03, 0x04, 0x05, 0x08, 0x05, 0x05, 0x04, 0x04, 0x05, 0x0A, 0x07,
        0x07, 0x06, 0x08, 0x0C, 0x0A, 0x0C, 0x0C, 0x0B, 0x0A, 0x0B, 0x0B, 0x0D,
        0x0E, 0x12, 0x10, 0x0D, 0x0E, 0x11, 0x0E, 0x0B, 0x0B, 0x10, 0x16, 0x10,
        0x11, 0x13, 0x14, 0x15, 0x15, 0x15, 0x0C, 0x0F, 0x17, 0x18, 0x16, 0x14,
        0x18, 0x12, 0x14, 0x15, 0x14, 0xFF, 0xC0, 0x00, 0x0B, 0x08, 0x00, 0x01,
        0x00, 0x01, 0x01, 0x01, 0x11, 0x00, 0xFF, 0xC4, 0x00, 0x14, 0x00, 0x01,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x09, 0xFF, 0xC4, 0x00, 0x14, 0x10, 0x01, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0xFF, 0xDA, 0x00, 0x08, 0x01, 0x01, 0x00, 0x00, 0x3F, 0x00,
        0xD2, 0xCF, 0x20, 0xFF, 0xD9,
    ]
)


def _import_cv2_and_numpy() -> tuple[Any, Any]:
    try:
        import cv2  # type: ignore[import-not-found,import-untyped,unused-ignore]
        import numpy as np  # type: ignore[import-not-found,import-untyped,unused-ignore]
    except ImportError as exc:
        raise PanelStylizationError("opencv-python-headless and numpy are not installed") from exc
    return cv2, np


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise PanelStylizationError("panel stylization exceeded the configured time budget")


def _effective_timeout(default: float, override: float | None) -> float:
    return default if override is None else min(default, override)


class OpenCVPanelStylizer(PanelStylizerPort):
    """Applies smart-crop and OpenCV comic filters to extracted candidate frames."""

    def __init__(
        self,
        *,
        jpeg_quality: int = 90,
        timeout_seconds: float = 60.0,
    ) -> None:
        self._jpeg_quality = max(50, min(100, jpeg_quality))
        self._timeout_seconds = max(1.0, timeout_seconds)

    @property
    def stylizer_id(self) -> str:
        return "opencv"

    def stylize_panel(
        self,
        *,
        panel_id: str,
        src_path: Path | None,
        dest_path: Path,
        crop_box: NormalizedRect,
        style_preset: StylePreset = "comic_ink",
        max_dimension: int = 1600,
        timeout_seconds: float | None = None,
    ) -> StylizedPanelAsset:
        cv2, np_mod = _import_cv2_and_numpy()
        deadline = time.monotonic() + _effective_timeout(self._timeout_seconds, timeout_seconds)
        is_placeholder = src_path is None
        image = self._load_and_crop(cv2, np_mod, src_path, crop_box)
        _check_deadline(deadline)
        resized = resize_bounded(cv2, image, max_dimension)
        styled = resized if is_placeholder else apply_style_filter(cv2, resized, style_preset)
        _check_deadline(deadline)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        params = [int(cv2.IMWRITE_JPEG_QUALITY), self._jpeg_quality]
        ok = cv2.imwrite(str(dest_path), styled, params)
        if not ok or not dest_path.exists():
            raise PanelStylizationError(f"Failed to encode stylized panel: {panel_id}")
        size_bytes = dest_path.stat().st_size
        _check_deadline(deadline)
        height, width = int(styled.shape[0]), int(styled.shape[1])
        return StylizedPanelAsset(
            panel_id=panel_id,
            local_path=dest_path,
            content_type="image/jpeg",
            width=width,
            height=height,
            size_bytes=size_bytes,
            style_preset=style_preset,
            is_placeholder=is_placeholder,
        )

    @staticmethod
    def _load_and_crop(
        cv2: Any,
        np_mod: Any,
        src_path: Path | None,
        crop_box: NormalizedRect,
    ) -> Any:
        if src_path is None:
            return make_placeholder_canvas(np_mod)
        frame = cv2.imread(str(src_path))
        if frame is None or getattr(frame, "size", 0) == 0:
            raise PermanentStageError(f"Unreadable source frame image: {src_path.name}")
        h, w = int(frame.shape[0]), int(frame.shape[1])
        x1, y1, x2, y2 = crop_pixel_bounds(w, h, crop_box)
        return frame[y1:y2, x1:x2]


class StubPanelStylizer(PanelStylizerPort):
    """Deterministic dependency-free stylizer for unit tests and local dry runs."""

    @property
    def stylizer_id(self) -> str:
        return "stub"

    def stylize_panel(
        self,
        *,
        panel_id: str,
        src_path: Path | None,
        dest_path: Path,
        crop_box: NormalizedRect,
        style_preset: StylePreset = "comic_ink",
        max_dimension: int = 1600,
        timeout_seconds: float | None = None,
    ) -> StylizedPanelAsset:
        is_placeholder = src_path is None
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(_STUB_JPEG_BYTES)
        return StylizedPanelAsset(
            panel_id=panel_id,
            local_path=dest_path,
            content_type="image/jpeg",
            width=1,
            height=1,
            size_bytes=len(_STUB_JPEG_BYTES),
            style_preset=style_preset,
            is_placeholder=is_placeholder,
        )


def build_panel_stylizer(
    backend: StylizerBackend,
    *,
    timeout_seconds: float = 60.0,
) -> PanelStylizerPort:
    """Construct the configured PanelStylizerPort implementation."""
    if backend == "stub":
        return StubPanelStylizer()
    if backend == "opencv":
        return OpenCVPanelStylizer(timeout_seconds=timeout_seconds)
    raise ValueError(f"Unsupported stylizer backend: {backend}")
