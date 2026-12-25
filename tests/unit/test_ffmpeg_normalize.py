"""Real-ffmpeg checks for normalize geometry (skipped when ffmpeg is absent)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from packages.adapters.media.ffmpeg import FFmpegMediaAdapter

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not installed",
)


def _make(path: Path, size: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30", "-t", "1",
         "-pix_fmt", "yuv420p", str(path)],
        check=True, capture_output=True,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("src", "expected"),
    [("1080x1920", (1080, 1920)), ("3840x2160", (1920, 1080)), ("640x360", (640, 360))],
)
def test_normalize_preserves_orientation(
    tmp_path: Path, src: str, expected: tuple[int, int]
) -> None:
    media = FFmpegMediaAdapter()
    source = tmp_path / "in.mp4"
    _make(source, src)
    out_v, out_a = tmp_path / "v.mp4", tmp_path / "a.wav"
    media.normalize(source, out_v, out_a)
    probe = media.probe(out_v)
    assert (probe.width, probe.height) == expected
