"""OpenCV visual analysis adapter with pluggable face detection strategies."""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from packages.core.domain import (
    ExtractedFrame,
    FaceBox,
    MediaAnalysisResult,
    ShotBoundary,
)
from packages.core.errors import MediaAnalysisError, PermanentStageError
from packages.core.ports import MediaAnalysisPort

FaceDetectorKind = Literal["yunet", "haar", "none"]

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

_DEADLINE_ERROR_MSG = "media analysis exceeded the configured time budget"


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


class FaceDetectorStrategy(Protocol):
    """Strategy interface for pluggable face detection backends."""

    @property
    def strategy_id(self) -> str: ...

    def detect(
        self,
        cv2: Any,
        image: Any,
        width: int,
        height: int,
    ) -> tuple[FaceBox, ...]: ...


class NoOpFaceDetector:
    """Face detector strategy that performs no detection."""

    @property
    def strategy_id(self) -> str:
        return "none"

    def detect(
        self,
        cv2: Any,
        image: Any,
        width: int,
        height: int,
    ) -> tuple[FaceBox, ...]:
        del cv2, image, width, height
        return ()


class YuNetFaceDetector:
    """ONNX YuNet face detector backed by cv2.FaceDetectorYN."""

    def __init__(
        self,
        model_path: Path,
        *,
        model_id: str | None = None,
        score_threshold: float = 0.6,
    ) -> None:
        if not model_path.is_file():
            raise MediaAnalysisError(f"YuNet model file not found: {model_path}")
        self._model_path = model_path
        self._model_id = model_id or model_path.stem
        self._score_threshold = score_threshold
        self._detector: Any | None = None

    @property
    def strategy_id(self) -> str:
        return f"yunet:{self._model_id}"

    def _ensure_detector(self, cv2: Any, width: int, height: int) -> Any:
        if self._detector is None:
            self._detector = cv2.FaceDetectorYN.create(
                str(self._model_path),
                "",
                (width, height),
                score_threshold=self._score_threshold,
            )
        else:
            self._detector.setInputSize((width, height))
        return self._detector

    def detect(
        self,
        cv2: Any,
        image: Any,
        width: int,
        height: int,
    ) -> tuple[FaceBox, ...]:
        if width <= 0 or height <= 0:
            return ()
        detector = self._ensure_detector(cv2, width, height)
        _, raw_faces = detector.detect(image)
        if raw_faces is None:
            return ()
        return tuple(
            FaceBox(
                x=_clamp01(float(row[0]) / width),
                y=_clamp01(float(row[1]) / height),
                w=_clamp01(float(row[2]) / width),
                h=_clamp01(float(row[3]) / height),
                confidence=_clamp01(float(row[14])),
            )
            for row in raw_faces
        )


class HaarFaceDetector:
    """Classical Haar cascade face detector using frontalface_default."""

    def __init__(self, *, score_threshold: float = 0.6) -> None:
        self._score_threshold = score_threshold
        self._cascade: Any | None = None

    @property
    def strategy_id(self) -> str:
        return "haar"

    def _ensure_cascade(self, cv2: Any) -> Any:
        if self._cascade is None:
            xml_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
            cascade = cv2.CascadeClassifier(xml_path)
            if cascade.empty():
                raise MediaAnalysisError(f"failed to load Haar cascade: {xml_path}")
            self._cascade = cascade
        return self._cascade

    def detect(
        self,
        cv2: Any,
        image: Any,
        width: int,
        height: int,
    ) -> tuple[FaceBox, ...]:
        if width <= 0 or height <= 0:
            return ()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        rects = self._ensure_cascade(cv2).detectMultiScale(gray)
        if len(rects) == 0:
            return ()
        return tuple(
            FaceBox(
                x=_clamp01(float(x) / width),
                y=_clamp01(float(y) / height),
                w=_clamp01(float(w) / width),
                h=_clamp01(float(h) / height),
                confidence=self._score_threshold,
            )
            for x, y, w, h in rects
        )


def build_face_detector(
    kind: FaceDetectorKind,
    *,
    model_path: Path | None = None,
    model_id: str | None = None,
    score_threshold: float = 0.6,
) -> FaceDetectorStrategy:
    """Instantiate the requested face detector strategy."""
    if kind == "none":
        return NoOpFaceDetector()
    if kind == "haar":
        return HaarFaceDetector(score_threshold=score_threshold)
    if kind == "yunet":
        if model_path is None:
            raise MediaAnalysisError("model_path is required when face detector kind is 'yunet'")
        return YuNetFaceDetector(
            model_path,
            model_id=model_id,
            score_threshold=score_threshold,
        )
    raise MediaAnalysisError(f"unsupported face detector kind: {kind}")


@dataclass(frozen=True)
class _SampledFrame:
    timestamp_ms: int
    width: int
    height: int
    sharpness_score: float
    hist_diff: float
    spool_path: Path | None


def _group_shots(
    samples: list[_SampledFrame],
    *,
    scene_threshold: float,
    min_shot_ms: int,
) -> list[list[_SampledFrame]]:
    groups: list[list[_SampledFrame]] = [[samples[0]]]
    for sample in samples[1:]:
        current_start = groups[-1][0].timestamp_ms
        is_cut = sample.hist_diff >= scene_threshold
        long_enough = (sample.timestamp_ms - current_start) >= min_shot_ms
        if is_cut and long_enough:
            groups.append([sample])
        else:
            groups[-1].append(sample)
    return groups


def _ordered_spooled_samples(group: list[_SampledFrame]) -> list[_SampledFrame]:
    return sorted(
        (item for item in group if item.spool_path is not None),
        key=lambda item: item.sharpness_score,
        reverse=True,
    )


def _find_prune_candidate(
    samples: list[_SampledFrame],
    *,
    scene_threshold: float,
    min_shot_ms: int,
) -> int:
    groups = _group_shots(
        samples,
        scene_threshold=scene_threshold,
        min_shot_ms=min_shot_ms,
    )
    index_by_id = {id(item): idx for idx, item in enumerate(samples)}
    shot_spooled = [
        [index_by_id[id(item)] for item in group if item.spool_path is not None] for group in groups
    ]
    max_count = max(len(indices) for indices in shot_spooled)
    candidates: list[int] = []
    for indices in shot_spooled:
        if len(indices) == max_count:
            candidates.extend(indices)
    return min(candidates, key=lambda idx: samples[idx].sharpness_score)


def _prune_spool_files(
    samples: list[_SampledFrame],
    max_frames: int,
    *,
    scene_threshold: float,
    min_shot_ms: int,
) -> None:
    """Evict lowest-sharpness spooled JPEGs so disk usage stays bounded by max_frames."""
    limit = max(0, max_frames)
    while sum(1 for item in samples if item.spool_path is not None) > limit:
        weakest_idx = _find_prune_candidate(
            samples,
            scene_threshold=scene_threshold,
            min_shot_ms=min_shot_ms,
        )
        weakest = samples[weakest_idx]
        if weakest.spool_path is not None:
            weakest.spool_path.unlink(missing_ok=True)
        samples[weakest_idx] = _SampledFrame(
            timestamp_ms=weakest.timestamp_ms,
            width=weakest.width,
            height=weakest.height,
            sharpness_score=weakest.sharpness_score,
            hist_diff=weakest.hist_diff,
            spool_path=None,
        )


def _select_best_samples(
    samples: list[_SampledFrame],
    *,
    scene_threshold: float,
    min_shot_ms: int,
    max_frames: int,
) -> list[tuple[str, int, int, list[_SampledFrame]]]:
    """Group sampled frames into shots and select sharpest frames up to max_frames."""
    if not samples:
        return []
    groups = _group_shots(samples, scene_threshold=scene_threshold, min_shot_ms=min_shot_ms)
    shot_meta = [
        (
            f"shot_{idx:04d}",
            group[0].timestamp_ms,
            group[-1].timestamp_ms,
            _ordered_spooled_samples(group),
        )
        for idx, group in enumerate(groups, start=1)
    ]
    selected: dict[str, list[_SampledFrame]] = {shot_id: [] for shot_id, _, _, _ in shot_meta}
    remaining = max(0, max_frames)
    round_idx = 0
    while remaining > 0:
        added_any = False
        for shot_id, _, _, ordered in shot_meta:
            if round_idx < len(ordered) and remaining > 0:
                selected[shot_id].append(ordered[round_idx])
                remaining -= 1
                added_any = True
        if not added_any:
            break
        round_idx += 1

    return [
        (
            shot_id,
            start_ms,
            end_ms,
            sorted(selected[shot_id], key=lambda item: item.timestamp_ms),
        )
        for shot_id, start_ms, end_ms, _ in shot_meta
    ]


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise MediaAnalysisError(_DEADLINE_ERROR_MSG)


def _import_cv2() -> Any:
    try:
        import cv2  # type: ignore[import-not-found,import-untyped,unused-ignore]
    except ImportError as exc:
        raise MediaAnalysisError("opencv-python is not installed") from exc
    return cv2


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
    ) -> tuple[_SampledFrame, Any]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        hist_diff, next_hist = self._compute_hist_diff(cv2, gray, prev_hist)
        height, width = frame.shape[:2]
        spool_path = _spool_frame(cv2, frame, spool_dir, sample_index)
        sample = _SampledFrame(
            timestamp_ms=ts_ms,
            width=int(width),
            height=int(height),
            sharpness_score=sharpness,
            hist_diff=hist_diff,
            spool_path=spool_path,
        )
        return sample, next_hist

    def _sample_video(
        self,
        cv2: Any,
        video_path: Path,
        deadline: float | None,
        spool_dir: Path | None,
        max_frames: int,
    ) -> tuple[list[_SampledFrame], int]:
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise PermanentStageError(f"failed to open video: {video_path}")
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            step = max(1, round((fps * self._sample_interval_ms) / 1000.0)) if fps > 0 else 1
            samples: list[_SampledFrame] = []
            prev_hist: Any | None = None
            idx = 0
            last_ts_ms = 0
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
                    ts_ms = round((idx / fps) * 1000.0) if fps > 0 else idx * 1000
                    sample, prev_hist = self._capture_sample(
                        cv2, frame, ts_ms, prev_hist, spool_dir, len(samples)
                    )
                    samples.append(sample)
                    _prune_spool_files(
                        samples,
                        max_frames,
                        scene_threshold=self._scene_threshold,
                        min_shot_ms=self._min_shot_ms,
                    )
                    last_ts_ms = ts_ms
                idx += 1
            if idx == 0 or not samples:
                raise PermanentStageError(f"video contains 0 readable frames: {video_path}")
            duration_ms = (
                round((frame_count / fps) * 1000.0) if fps > 0 and frame_count > 0 else last_ts_ms
            )
            return samples, max(duration_ms, last_ts_ms)
        finally:
            cap.release()

    def _write_one_frame(
        self,
        cv2: Any,
        frames_dir: Path,
        shot_id: str,
        sample: _SampledFrame,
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
        grouped: list[tuple[str, int, int, list[_SampledFrame]]],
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
            grouped = _select_best_samples(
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
        filename = "frame_0001.jpg"
        (frames_dir / filename).write_bytes(_MINIMAL_JPEG_BYTES)
        face = FaceBox(x=0.25, y=0.2, w=0.5, h=0.6, confidence=0.99)
        frame = ExtractedFrame(
            frame_id="frame_0001",
            timestamp_ms=0,
            shot_id="shot_0001",
            local_filename=filename,
            sharpness_score=100.0,
            width=1,
            height=1,
            faces=(face,),
        )
        shot = ShotBoundary(
            shot_id="shot_0001",
            start_ms=0,
            end_ms=1000,
            candidate_frame_ids=("frame_0001",),
        )
        return MediaAnalysisResult(
            duration_ms=1000,
            analyzer_id="stub",
            shots=(shot,),
            frames=(frame,),
        )
