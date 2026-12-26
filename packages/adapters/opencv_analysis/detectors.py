"""Pluggable face detection strategies for Stage 4 (YuNet default, Haar and no-op for eval)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Protocol

from packages.core.domain import FaceBox
from packages.core.errors import MediaAnalysisError

FaceDetectorKind = Literal["yunet", "haar", "none"]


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
