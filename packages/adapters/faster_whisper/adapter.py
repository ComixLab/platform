"""faster-whisper transcription adapter and deterministic stub."""

from __future__ import annotations

import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from packages.core.domain import TranscriptResult, TranscriptSegment, TranscriptWord
from packages.core.errors import TranscriptionError
from packages.core.ports import TranscriptionPort


def _sec_to_ms(seconds: float) -> int:
    return round(seconds * 1000)


def _map_word(raw_word: Any) -> TranscriptWord:
    return TranscriptWord(
        word=str(getattr(raw_word, "word", "")),
        start_ms=_sec_to_ms(float(getattr(raw_word, "start", 0.0))),
        end_ms=_sec_to_ms(float(getattr(raw_word, "end", 0.0))),
        probability=float(getattr(raw_word, "probability", 0.0)),
    )


def map_whisper_segments(
    raw_segments: Iterable[Any],
    *,
    deadline: float | None = None,
) -> tuple[TranscriptSegment, ...]:
    """Convert faster-whisper segment objects into immutable TranscriptSegment records.

    ``deadline`` is a ``time.monotonic()`` value. faster-whisper decodes lazily while
    this loop iterates, so checking it per segment is what bounds total ASR time.
    """
    segments: list[TranscriptSegment] = []
    for index, raw_seg in enumerate(raw_segments):
        if deadline is not None and time.monotonic() > deadline:
            raise TranscriptionError("transcription exceeded the configured time budget")
        raw_words = getattr(raw_seg, "words", None) or ()
        words = tuple(_map_word(word) for word in raw_words)
        avg_logprob = getattr(raw_seg, "avg_logprob", None)
        no_speech_prob = getattr(raw_seg, "no_speech_prob", None)
        segments.append(
            TranscriptSegment(
                id=int(getattr(raw_seg, "id", index)),
                start_ms=_sec_to_ms(float(getattr(raw_seg, "start", 0.0))),
                end_ms=_sec_to_ms(float(getattr(raw_seg, "end", 0.0))),
                text=str(getattr(raw_seg, "text", "")),
                words=words,
                avg_logprob=None if avg_logprob is None else float(avg_logprob),
                no_speech_prob=None if no_speech_prob is None else float(no_speech_prob),
            )
        )
    return tuple(segments)


class FasterWhisperAdapter(TranscriptionPort):
    """TranscriptionPort implementation backed by faster-whisper."""

    def __init__(
        self,
        *,
        model_name: str = "small",
        model_id: str | None = None,
        device: str = "cpu",
        compute_type: str = "int8",
        beam_size: int = 5,
        timeout_s: float | None = None,
        vad_filter: bool = True,
        download_root: str | None = None,
        model: Any | None = None,
    ) -> None:
        self._model_name = model_name
        self._model_id = model_id or model_name
        self._device = device
        self._compute_type = compute_type
        self._beam_size = beam_size
        self._timeout_s = timeout_s
        self._vad_filter = vad_filter
        self._download_root = download_root
        self._model = model

    def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found,import-untyped,unused-ignore]
        except ImportError as exc:
            raise TranscriptionError(
                "faster-whisper is not installed; install the transcription extra."
            ) from exc
        kwargs: dict[str, Any] = {
            "device": self._device,
            "compute_type": self._compute_type,
        }
        if self._download_root is not None:
            kwargs["download_root"] = self._download_root
        try:
            self._model = WhisperModel(self._model_name, **kwargs)
        except Exception as exc:
            raise TranscriptionError(
                f"failed to load whisper model {self._model_name!r}: {exc}"
            ) from exc
        return self._model

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
    ) -> TranscriptResult:
        model = self._get_model()
        deadline = None if self._timeout_s is None else time.monotonic() + self._timeout_s
        try:
            raw_segments, info = model.transcribe(
                str(audio_path),
                language=language,
                word_timestamps=True,
                beam_size=self._beam_size,
                vad_filter=self._vad_filter,
            )
            segments = map_whisper_segments(raw_segments, deadline=deadline)
        except TranscriptionError:
            raise
        except Exception as exc:
            raise TranscriptionError(f"transcription failed for {audio_path}: {exc}") from exc
        return TranscriptResult(
            language=str(getattr(info, "language", language or "")),
            language_probability=float(getattr(info, "language_probability", 0.0)),
            duration_ms=_sec_to_ms(float(getattr(info, "duration", 0.0))),
            model_name=self._model_id,
            segments=segments,
        )


class StubTranscriptionAdapter(TranscriptionPort):
    """Deterministic TranscriptionPort implementation for offline testing."""

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: str | None = None,
    ) -> TranscriptResult:
        del audio_path
        return TranscriptResult(
            language=language or "en",
            language_probability=1.0,
            duration_ms=1000,
            model_name="stub",
            segments=(),
        )
