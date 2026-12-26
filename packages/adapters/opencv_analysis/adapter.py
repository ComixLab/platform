"""OpenCV analyzer: samples frames, groups shots, selects sharp frames, detects faces."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

from packages.adapters.opencv_analysis.detectors import (
    FaceDetectorKind,
    FaceDetectorStrategy,
    HaarFaceDetector,
    NoOpFaceDetector,
    YuNetFaceDetector,
    build_face_detector,
)
from packages.adapters.opencv_analysis.sampling import (
    SampledFrame,
    prune_spool_files,
    select_best_samples,
)
from packages.adapters.opencv_analysis.stub import StubMediaAnalyzer
from packages.core.domain import ExtractedFrame, MediaAnalysisResult, ShotBoundary
from packages.core.errors import MediaAnalysisError, PermanentStageError
from packages.core.ports import MediaAnalysisPort

# Re-exported so existing imports (`from ...opencv_analysis.adapter import X`) keep working.
__all__ = [
    "FaceDetectorKind",
    "FaceDetectorStrategy",
    "HaarFaceDetector",
    "NoOpFaceDetector",
    "OpenCVMediaAnalyzer",
    "StubMediaAnalyzer",
    "YuNetFaceDetector",
    "build_face_detector",
]


_DEADLINE_ERROR_MSG = "media analysis exceeded the configured time budget"


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise MediaAnalysisError(_DEADLINE_ERROR_MSG)


def _import_cv2() -> Any:
    try:
        import cv2  # type: ignore[import-not-found,import-untyped,unused-ignore]
    except ImportError as exc:
        raise MediaAnalysisError("opencv-python is not installed") from exc
    return cv2


def _timestamp_ms(frame_index: int, fps: float) -> int:
    return round((frame_index / fps) * 1000.0) if fps > 0 else frame_index * 1000


def _duration_ms(frame_count: int, fps: float, fallback_ms: int) -> int:
    if fps > 0 and frame_count > 0:
        return round((frame_count / fps) * 1000.0)
    return fallback_ms


def _spool_frame(
    cv2: Any,
    frame: Any,
    spool_dir: Path | None,
    sample_index: int,
) -> Path | None:
    if spool_dir is None:
        return None
    spool_path = spool_dir / f"s_{sample_index:06d}.jpg"
    ok = cv2.imwrite(str(spool_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise MediaAnalysisError(f"failed to write spooled frame: {spool_path}")
    return spool_path


class OpenCVMediaAnalyzer(MediaAnalysisPort):
    """OpenCV-based visual analyzer extracting shots, sharp frames, and faces."""

    def __init__(
        self,
        *,
        face_detector: FaceDetectorStrategy | None = None,
        sample_interval_ms: int = 500,
        scene_threshold: float = 0.35,
        min_shot_ms: int = 1000,
        timeout_seconds: float = 120.0,
    ) -> None:
        self._face_detector: FaceDetectorStrategy = face_detector or NoOpFaceDetector()
        self._sample_interval_ms = max(1, sample_interval_ms)
        self._scene_threshold = scene_threshold
        self._min_shot_ms = max(0, min_shot_ms)
        self._timeout_seconds = timeout_seconds

    @property
    def analyzer_id(self) -> str:
        return f"opencv+{self._face_detector.strategy_id}"

    def _compute_hist_diff(self, cv2: Any, gray: Any, prev_hist: Any | None) -> tuple[float, Any]:
        hist = cv2.calcHist([gray], [0], None, [64], [0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is None:
            return 0.0, hist
        diff = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
        return diff, hist

    def _capture_sample(
        self,
        cv2: Any,
        frame: Any,
        ts_ms: int,
        prev_hist: Any | None,
        spool_dir: Path | None,
        sample_index: int,
    ) -> tuple[SampledFrame, Any]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        hist_diff, next_hist = self._compute_hist_diff(cv2, gray, prev_hist)
        height, width = frame.shape[:2]
        spool_path = _spool_frame(cv2, frame, spool_dir, sample_index)
        sample = SampledFrame(
            timestamp_ms=ts_ms,
            width=int(width),
            height=int(height),
            sharpness_score=sharpness,
            hist_diff=hist_diff,
            spool_path=spool_path,
        )
        return sample, next_hist

    def _fps_and_step(self, cv2: Any, cap: Any) -> tuple[float, int]:
        """Return the stream fps and how many frames to advance between samples."""
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        step = max(1, round((fps * self._sample_interval_ms) / 1000.0)) if fps > 0 else 1
        return fps, step

    def _prune(self, samples: list[SampledFrame], max_frames: int) -> None:
        prune_spool_files(
            samples,
            max_frames,
            scene_threshold=self._scene_threshold,
            min_shot_ms=self._min_shot_ms,
        )

    def _sample_video(
        self,
        cv2: Any,
        video_path: Path,
        deadline: float | None,
        spool_dir: Path | None,
        max_frames: int,
    ) -> tuple[list[SampledFrame], int]:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise PermanentStageError(f"failed to open video: {video_path}")
        try:
            fps, step = self._fps_and_step(cv2, cap)
            samples: list[SampledFrame] = []
            prev_hist: Any | None = None
            idx, last_ts_ms = 0, 0
            while True:
                _check_deadline(deadline)
                # grab() advances without the colour-convert/copy cost of read(); a 30-minute
                # clip is ~54k frames but only ~3.6k are sampled.
                if not cap.grab():
                    break
                if idx % step == 0:
                    ok, frame = cap.retrieve()
                    if not ok:
                        break
                    ts_ms = _timestamp_ms(idx, fps)
                    sample, prev_hist = self._capture_sample(
                        cv2, frame, ts_ms, prev_hist, spool_dir, len(samples)
                    )
                    samples.append(sample)
                    self._prune(samples, max_frames)
                    last_ts_ms = ts_ms
                idx += 1
            if idx == 0 or not samples:
                raise PermanentStageError(f"video contains 0 readable frames: {video_path}")
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            return samples, max(_duration_ms(frame_count, fps, last_ts_ms), last_ts_ms)
        finally:
            cap.release()

    def _write_one_frame(
        self,
        cv2: Any,
        frames_dir: Path,
        shot_id: str,
        sample: SampledFrame,
        frame_counter: int,
        deadline: float | None,
    ) -> ExtractedFrame:
        _check_deadline(deadline)
        if sample.spool_path is None:
            raise MediaAnalysisError("selected sample is missing its spooled frame path")
        image = cv2.imread(str(sample.spool_path))
        if image is None:
            raise MediaAnalysisError(f"failed to read spooled frame: {sample.spool_path}")
        frame_id = f"frame_{frame_counter:04d}"
        filename = f"{frame_id}.jpg"
        out_path = frames_dir / filename
        ok = cv2.imwrite(str(out_path), image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            raise MediaAnalysisError(f"failed to write extracted frame: {out_path}")
        faces = self._face_detector.detect(cv2, image, sample.width, sample.height)
        return ExtractedFrame(
            frame_id=frame_id,
            timestamp_ms=sample.timestamp_ms,
            shot_id=shot_id,
            local_filename=filename,
            sharpness_score=sample.sharpness_score,
            width=sample.width,
            height=sample.height,
            faces=faces,
        )

    def _write_selected_frames(
        self,
        cv2: Any,
        frames_dir: Path,
        grouped: list[tuple[str, int, int, list[SampledFrame]]],
        deadline: float | None,
    ) -> tuple[list[ShotBoundary], list[ExtractedFrame]]:
        extracted_frames: list[ExtractedFrame] = []
        shots: list[ShotBoundary] = []
        frame_counter = 1
        for shot_id, start_ms, end_ms, shot_samples in grouped:
            shot_frame_ids: list[str] = []
            for sample in shot_samples:
                frame = self._write_one_frame(
                    cv2, frames_dir, shot_id, sample, frame_counter, deadline
                )
                extracted_frames.append(frame)
                shot_frame_ids.append(frame.frame_id)
                frame_counter += 1
            shots.append(
                ShotBoundary(
                    shot_id=shot_id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    candidate_frame_ids=tuple(shot_frame_ids),
                )
            )
        return shots, extracted_frames

    def _analyze_impl(
        self,
        video_path: Path,
        frames_dir: Path,
        *,
        max_frames: int,
    ) -> MediaAnalysisResult:
        cv2 = _import_cv2()
        frames_dir.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self._timeout_seconds if self._timeout_seconds > 0 else None
        with tempfile.TemporaryDirectory(prefix="cxl_spool_") as spool_dir:
            active_spool = Path(spool_dir) if max_frames > 0 else None
            samples, duration_ms = self._sample_video(
                cv2, video_path, deadline, active_spool, max_frames
            )
            grouped = select_best_samples(
                samples,
                scene_threshold=self._scene_threshold,
                min_shot_ms=self._min_shot_ms,
                max_frames=max_frames,
            )
            shots, extracted_frames = self._write_selected_frames(
                cv2, frames_dir, grouped, deadline
            )
        if deadline is not None and time.monotonic() > deadline:
            raise MediaAnalysisError(_DEADLINE_ERROR_MSG)
        return MediaAnalysisResult(
            duration_ms=duration_ms,
            analyzer_id=self.analyzer_id,
            shots=tuple(shots),
            frames=tuple(extracted_frames),
        )

    def analyze(
        self,
        video_path: Path,
        frames_dir: Path,
        *,
        max_frames: int = 120,
    ) -> MediaAnalysisResult:
        try:
            return self._analyze_impl(video_path, frames_dir, max_frames=max_frames)
        except (MediaAnalysisError, PermanentStageError):
            raise
        except Exception as exc:
            raise MediaAnalysisError(f"OpenCV analysis failed: {exc}") from exc
