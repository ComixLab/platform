"""faster-whisper transcription adapter package."""

from packages.adapters.faster_whisper.adapter import (
    FasterWhisperAdapter,
    StubTranscriptionAdapter,
    map_whisper_segments,
)

__all__ = [
    "FasterWhisperAdapter",
    "StubTranscriptionAdapter",
    "map_whisper_segments",
]
