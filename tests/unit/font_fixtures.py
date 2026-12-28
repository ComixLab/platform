"""Fake font files for exporter tests (names follow the Debian/Google Fonts conventions)."""

from __future__ import annotations

from pathlib import Path

FAKE_FONT_FILES = (
    "comic-neue/ComicNeue-Regular.otf",
    "comic-neue/ComicNeue-Bold.otf",
    "baloo2/Baloo2[wght].ttf",
    "inter/Inter-Regular.ttf",
    "inter/Inter-Light.ttf",
    "inter-tight/InterTight-Regular.ttf",
    "noto/NotoSansDevanagari-Regular.ttf",
)


def write_fake_fonts(root: Path, names: tuple[str, ...] = FAKE_FONT_FILES) -> Path:
    """Create placeholder font files under ``root`` and return it."""
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x00\x01\x00\x00fake-font")
    return root
