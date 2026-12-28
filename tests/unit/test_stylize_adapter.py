"""Unit tests for Stage 8 panel stylizer filters, StubPanelStylizer, and OpenCVPanelStylizer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packages.adapters.panel_stylizer import (
    OpenCVPanelStylizer,
    StubPanelStylizer,
    build_panel_stylizer,
)
from packages.adapters.panel_stylizer import adapter as adapter_mod
from packages.adapters.panel_stylizer.filters import (
    apply_halftone_pop,
    bounded_dimensions,
    crop_pixel_bounds,
    make_placeholder_canvas,
)
from packages.core.domain import NormalizedRect
from packages.core.errors import PanelStylizationError, PermanentStageError


class _FakeArray:
    """Minimal 2D/3D array stand-in for testing OpenCVPanelStylizer without cv2/numpy."""

    def __init__(self, height: int, width: int, channels: int = 3) -> None:
        self.shape = (height, width, channels) if channels > 1 else (height, width)
        self.size = height * width * channels
        self.dtype = "uint8"

    def __getitem__(self, key: Any) -> _FakeArray:
        if isinstance(key, tuple) and len(key) >= 2:
            ys, xs = key[0], key[1]
            h = max(1, (ys.stop or self.shape[0]) - (ys.start or 0))
            w = max(1, (xs.stop or self.shape[1]) - (xs.start or 0))
            c = self.shape[2] if len(self.shape) == 3 else 1
            return _FakeArray(h, w, c)
        return self

    def __setitem__(self, _key: Any, _value: Any) -> None:
        pass

    def __floordiv__(self, other: int) -> _FakeArray:
        return self

    def __mul__(self, other: Any) -> _FakeArray:
        return self

    def __add__(self, other: int) -> _FakeArray:
        return self

    def clip(self, _lo: int, _hi: int) -> _FakeArray:
        return self

    def astype(self, _dtype: Any) -> _FakeArray:
        return self

    def copy(self) -> _FakeArray:
        c = self.shape[2] if len(self.shape) == 3 else 1
        return _FakeArray(self.shape[0], self.shape[1], c)


class _FakeNumpy:
    uint8 = "uint8"
    float32 = "float32"

    @staticmethod
    def full(shape: tuple[int, int, int], _val: int, dtype: Any = None) -> _FakeArray:
        return _FakeArray(shape[0], shape[1], shape[2])

    @staticmethod
    def clip(arr: _FakeArray, _lo: int, _hi: int) -> _FakeArray:
        return arr

    @staticmethod
    def stack(items: list[_FakeArray], axis: int = -1) -> _FakeArray:
        return _FakeArray(items[0].shape[0], items[0].shape[1], len(items))


class _FakeCV2:
    INTER_AREA = 3
    COLOR_BGR2GRAY = 6
    COLOR_GRAY2BGR = 8
    COLOR_BGR2HSV = 40
    COLOR_HSV2BGR = 54
    ADAPTIVE_THRESH_MEAN_C = 0
    THRESH_BINARY = 0
    IMWRITE_JPEG_QUALITY = 1

    def __init__(self, *, decode_ok: bool = True, write_ok: bool = True) -> None:
        self.decode_ok = decode_ok
        self.write_ok = write_ok

    def imread(self, _path: str) -> _FakeArray | None:
        return _FakeArray(1080, 1920, 3) if self.decode_ok else None

    def resize(self, img: _FakeArray, dsize: tuple[int, int], interpolation: int = 0) -> _FakeArray:
        return _FakeArray(dsize[1], dsize[0], 3)

    def bilateralFilter(self, img: _FakeArray, *_a: Any, **_kw: Any) -> _FakeArray:  # noqa: N802
        return img

    def cvtColor(self, img: _FakeArray, code: int) -> _FakeArray:  # noqa: N802
        return _FakeArray(img.shape[0], img.shape[1], 1 if code == self.COLOR_BGR2GRAY else 3)

    def medianBlur(self, img: _FakeArray, _k: int) -> _FakeArray:  # noqa: N802
        return img

    def adaptiveThreshold(self, img: _FakeArray, *_a: Any, **_kw: Any) -> _FakeArray:  # noqa: N802
        return img

    def bitwise_and(self, img: _FakeArray, _other: _FakeArray, mask: Any = None) -> _FakeArray:
        return img

    def split(self, img: _FakeArray) -> tuple[_FakeArray, _FakeArray, _FakeArray]:
        ch = _FakeArray(img.shape[0], img.shape[1], 1)
        return ch, ch, ch

    def merge(self, channels: list[_FakeArray]) -> _FakeArray:
        return _FakeArray(channels[0].shape[0], channels[0].shape[1], 3)

    def convertScaleAbs(self, img: _FakeArray, *_a: Any, **_kw: Any) -> _FakeArray:  # noqa: N802
        return img

    def Canny(self, img: _FakeArray, _t1: int, _t2: int) -> _FakeArray:  # noqa: N802
        return img

    def bitwise_not(self, img: _FakeArray) -> _FakeArray:
        return img

    def imwrite(self, path: str, _img: _FakeArray, _params: list[int]) -> bool:
        if not self.write_ok:
            return False
        Path(path).write_bytes(b"\xff\xd8fake-jpeg\xff\xd9")
        return True


def test_crop_and_resize_math_guards() -> None:
    assert crop_pixel_bounds(1920, 1080, NormalizedRect(0.25, 0.25, 0.5, 0.5)) == (
        480, 270, 1440, 810,
    )
    x0, y0, x1, y1 = crop_pixel_bounds(100, 100, NormalizedRect(0.99, 0.99, 0.0, 0.0))
    assert x1 > x0 and y1 > y0
    assert bounded_dimensions(2000, 1000, 1000) == (1000, 500)
    assert bounded_dimensions(640, 480, 1600) == (640, 480)
    canvas = make_placeholder_canvas(_FakeNumpy(), width=800, height=450)
    assert canvas.shape == (450, 800, 3)


def test_stub_stylizer_writes_jpeg_and_factory_routing() -> None:
    assert isinstance(build_panel_stylizer("stub"), StubPanelStylizer)
    assert isinstance(build_panel_stylizer("opencv"), OpenCVPanelStylizer)
    with pytest.raises(ValueError, match="Unsupported stylizer backend"):
        build_panel_stylizer("invalid")


def test_stub_stylizer_outputs_asset_and_handles_placeholder(tmp_path: Path) -> None:
    stylizer = StubPanelStylizer()
    dest = tmp_path / "out.jpg"
    asset = stylizer.stylize_panel(
        panel_id="p1_1",
        src_path=None,
        dest_path=dest,
        crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0),
        style_preset="comic_ink",
        max_dimension=1600,
    )
    assert dest.exists() and asset.size_bytes == dest.stat().st_size
    assert asset.width == 1 and asset.height == 1
    assert asset.is_placeholder is True and asset.content_type == "image/jpeg"


@pytest.mark.parametrize("preset", ["comic_ink", "halftone_pop", "clean"])
def test_opencv_stylizer_applies_all_presets_and_placeholder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, preset: Any
) -> None:
    monkeypatch.setattr(adapter_mod, "_import_cv2_and_numpy", lambda: (_FakeCV2(), _FakeNumpy()))
    stylizer = OpenCVPanelStylizer(timeout_seconds=10.0)
    src = tmp_path / "src.jpg"
    src.write_bytes(b"frame")
    out = tmp_path / f"out_{preset}.jpg"

    asset = stylizer.stylize_panel(
        panel_id="p1_1",
        src_path=src,
        dest_path=out,
        crop_box=NormalizedRect(0.1, 0.1, 0.8, 0.8),
        style_preset=preset,
        max_dimension=800,
    )
    assert out.exists() and asset.width == 800 and asset.height == 450
    assert asset.is_placeholder is False and asset.style_preset == preset

    ph_out = tmp_path / f"ph_{preset}.jpg"
    ph_asset = stylizer.stylize_panel(
        panel_id="p1_2",
        src_path=None,
        dest_path=ph_out,
        crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0),
        style_preset=preset,
        max_dimension=800,
    )
    assert ph_asset.is_placeholder is True and ph_asset.width == 800


def test_opencv_stylizer_error_and_timeout_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    src = tmp_path / "src.jpg"
    src.write_bytes(b"corrupt")
    monkeypatch.setattr(
        adapter_mod, "_import_cv2_and_numpy", lambda: (_FakeCV2(decode_ok=False), _FakeNumpy())
    )
    with pytest.raises(PermanentStageError, match="Unreadable source frame image"):
        OpenCVPanelStylizer().stylize_panel(
            panel_id="p1_1",
            src_path=src,
            dest_path=tmp_path / "o1.jpg",
            crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0),
            style_preset="comic_ink",
            max_dimension=800,
        )

    monkeypatch.setattr(
        adapter_mod, "_import_cv2_and_numpy", lambda: (_FakeCV2(write_ok=False), _FakeNumpy())
    )
    with pytest.raises(PanelStylizationError, match="Failed to encode"):
        OpenCVPanelStylizer().stylize_panel(
            panel_id="p1_1",
            src_path=src,
            dest_path=tmp_path / "o2.jpg",
            crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0),
            style_preset="clean",
            max_dimension=800,
        )

class _PixelArray:
    def __init__(self, values: list[int], dtype: str = "uint8") -> None:
        self.dtype = dtype
        self.values = [v % 256 for v in values] if dtype == "uint8" else list(values)
        self.shape = (1, len(values), 3)

    def astype(self, dtype: str) -> _PixelArray:
        return _PixelArray(self.values, dtype=dtype)

    def __floordiv__(self, other: int) -> _PixelArray:
        return _PixelArray([v // other for v in self.values], dtype=self.dtype)

    def __mul__(self, other: int) -> _PixelArray:
        return _PixelArray([v * other for v in self.values], dtype=self.dtype)

    def __add__(self, other: int) -> _PixelArray:
        return _PixelArray([v + other for v in self.values], dtype=self.dtype)

    def clip(self, lo: int, hi: int) -> _PixelArray:
        return _PixelArray([max(lo, min(hi, v)) for v in self.values], dtype=self.dtype)


def test_apply_halftone_pop_clamps_high_values_without_uint8_wraparound() -> None:
    class _PassCV2(_FakeCV2):
        def cvtColor(self, img: Any, _code: int) -> Any:  # noqa: N802
            return img

        def split(self, img: Any) -> tuple[Any, Any, Any]:
            return img, img, img

        def merge(self, channels: Any) -> Any:
            return channels[0]

        def bitwise_and(self, img: Any, _other: Any, mask: Any = None) -> Any:
            return img

    pixels = _PixelArray([0, 239, 240, 255], dtype="uint8")
    out = apply_halftone_pop(_PassCV2(), pixels)
    assert out.dtype == "uint8"
    assert out.values == [24, 216, 255, 255]


def test_opencv_stylizer_enforces_post_encode_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ticks = iter([0.0, 0.5, 0.9, 2.0])
    monkeypatch.setattr(adapter_mod.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(adapter_mod, "_import_cv2_and_numpy", lambda: (_FakeCV2(), _FakeNumpy()))
    with pytest.raises(PanelStylizationError, match="exceeded the configured time budget"):
        OpenCVPanelStylizer(timeout_seconds=1.0).stylize_panel(
            panel_id="p1_1",
            src_path=None,
            dest_path=tmp_path / "late.jpg",
            crop_box=NormalizedRect(0.0, 0.0, 1.0, 1.0),
            style_preset="clean",
            max_dimension=800,
        )
