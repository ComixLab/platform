"""Deterministic stub analyzer for local tests without OpenCV."""

from __future__ import annotations

from pathlib import Path

from packages.core.domain import ExtractedFrame, FaceBox, MediaAnalysisResult, ShotBoundary
from packages.core.ports import MediaAnalysisPort

_MINIMAL_JPEG_BYTES = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00"
    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t"
    b"\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a"
    b"\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342"
    b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    b"\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00"
    b"\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t"
    b"\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xfb\xd2\x8a(\x03"
    b"\xff\xd9"
)


def _single_shot_and_frame() -> tuple[ShotBoundary, ExtractedFrame]:
    frame = ExtractedFrame(
        frame_id="frame_0001",
        timestamp_ms=0,
        shot_id="shot_0001",
        local_filename="frame_0001.jpg",
        sharpness_score=100.0,
        width=1,
        height=1,
        faces=(FaceBox(x=0.25, y=0.2, w=0.5, h=0.6, confidence=0.99),),
    )
    shot = ShotBoundary(
        shot_id="shot_0001", start_ms=0, end_ms=1000, candidate_frame_ids=("frame_0001",)
    )
    return shot, frame


class StubMediaAnalyzer(MediaAnalysisPort):
    """Deterministic stub analyzer for local tests without OpenCV."""

    def analyze(
        self,
        video_path: Path,
        frames_dir: Path,
        *,
        max_frames: int = 120,
    ) -> MediaAnalysisResult:
        del video_path
        if max_frames <= 0:
            return MediaAnalysisResult(
                duration_ms=10_000,
                analyzer_id="stub",
                shots=(),
                frames=(),
            )
        frames_dir.mkdir(parents=True, exist_ok=True)
        (frames_dir / "frame_0001.jpg").write_bytes(_MINIMAL_JPEG_BYTES)
        shot, frame = _single_shot_and_frame()
        return MediaAnalysisResult(
            duration_ms=1000,
            analyzer_id="stub",
            shots=(shot,),
            frames=(frame,),
        )
