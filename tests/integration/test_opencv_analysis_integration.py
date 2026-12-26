"""Real OpenCV integration test for Stage 4 spooling and JPEG output."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.adapters.opencv_analysis.adapter import NoOpFaceDetector, OpenCVMediaAnalyzer


def test_opencv_media_analyzer_real_video_roundtrip(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")

    width, height, fps = 64, 64, 10
    video_path = tmp_path / "tiny.avi"
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(video_path), fourcc, float(fps), (width, height))
    assert writer.isOpened()
    try:
        for idx in range(20):
            color = (20, 20, 220) if idx < 10 else (220, 20, 20)
            frame = np.full((height, width, 3), color, dtype=np.uint8)
            cv2.rectangle(frame, (8, 8), (56, 56), (255, 255, 255), 2)
            writer.write(frame)
    finally:
        writer.release()

    frames_dir = tmp_path / "frames"
    analyzer = OpenCVMediaAnalyzer(
        face_detector=NoOpFaceDetector(),
        sample_interval_ms=200,
        min_shot_ms=400,
    )
    result = analyzer.analyze(video_path, frames_dir, max_frames=2)

    assert result.duration_ms > 0
    assert len(result.shots) >= 1
    assert 1 <= len(result.frames) <= 2
    for frame in result.frames:
        decoded = cv2.imread(str(frames_dir / frame.local_filename))
        assert decoded is not None
        assert decoded.shape[:2] == (height, width)
