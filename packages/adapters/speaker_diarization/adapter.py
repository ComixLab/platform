"""Strategy-based speaker diarization adapters for R1-Alpha (ADR-0009).

Implements SpeakerDiarizationPort with lightweight, zero-ML-dependency strategies:
- ``pause_heuristic``: groups segments using pause gaps + shot-boundary changes
  from Stage 4 visual analysis (default for R1-Alpha multi-speaker drafts).
- ``single_speaker``: assigns all transcript segments to one speaker cluster
  (zero false splits for solo vlogs/narrators).
- ``stub``: deterministic test stub.

Real audio-embedding diarization (e.g. pyannote or Sherpa-ONNX) slots behind the
same ``SpeakerDiarizationPort`` in R1-Beta without modifying core or API code.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Literal

from packages.core.domain import (
    CandidateFrame,
    MediaAnalysisDocument,
    SpeakerCluster,
    SpeakerDiarizationResult,
    SpeakerTurn,
    TranscriptDocument,
    TranscriptSegment,
)
from packages.core.ports import SpeakerDiarizationPort

DiarizerKind = Literal["stub", "single_speaker", "pause_heuristic"]
MAX_SPEAKER_NAME_CHARS = 40
# A shot change lets a shorter pause start a new turn (milliseconds).
SHOT_CHANGE_MIN_GAP_MS = 300


def _is_name_start(ch: str) -> bool:
    return unicodedata.category(ch).startswith("L")


def _is_name_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat.startswith(("L", "M", "N")) or ch in " '.-"


def _parse_suggested_names(character_notes: str | None) -> list[str]:
    """Extract Unicode character names (preserving combining marks) from character_notes."""
    if not character_notes:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for raw_line in re.split(r"[\n,;]+", character_notes):
        cleaned = re.sub(r"^\s*[-*]\s*", "", raw_line.strip())
        head = re.split(r"[:(]", cleaned, maxsplit=1)[0].strip()
        if not head or len(head) > MAX_SPEAKER_NAME_CHARS or not _is_name_start(head[0]):
            continue
        if not all(_is_name_char(ch) for ch in head):
            continue
        lowered = head.lower()
        if lowered not in seen:
            seen.add(lowered)
            names.append(head)
    return names


def _pick_sample_frame_id(
    start_ms: int,
    end_ms: int,
    frames: tuple[CandidateFrame, ...],
) -> str | None:
    """Pick the best preview frame overlapping [start_ms, end_ms], preferring faces & sharpness."""
    if not frames:
        return None
    midpoint = (start_ms + end_ms) // 2
    overlapping = [f for f in frames if start_ms <= f.timestamp_ms <= end_ms]
    pool = overlapping if overlapping else list(frames)

    def _score(frame: CandidateFrame) -> tuple[int, float, int]:
        has_face = 1 if frame.faces else 0
        distance = abs(frame.timestamp_ms - midpoint)
        return (has_face, frame.sharpness_score, -distance)

    return max(pool, key=_score).frame_id


def _shot_id_at(timestamp_ms: int, analysis: MediaAnalysisDocument | None) -> str | None:
    """Return the shot_id containing timestamp_ms, if visual analysis is available."""
    if analysis is None:
        return None
    for shot in analysis.shots:
        if shot.start_ms <= timestamp_ms <= shot.end_ms:
            return shot.shot_id
    return None


def _build_clusters(
    turns: list[SpeakerTurn],
    *,
    frames: tuple[CandidateFrame, ...],
    suggested_names: list[str],
) -> tuple[SpeakerCluster, ...]:
    """Aggregate per-segment turns into ordered SpeakerCluster summaries."""
    grouped: dict[str, list[SpeakerTurn]] = {}
    for turn in turns:
        grouped.setdefault(turn.speaker_id, []).append(turn)

    clusters: list[SpeakerCluster] = []
    for idx, (speaker_id, speaker_turns) in enumerate(grouped.items()):
        total_ms = sum(max(0, t.end_ms - t.start_ms) for t in speaker_turns)
        # Pick the longest spoken turn as the representative quote for user confirmation.
        sample = max(speaker_turns, key=lambda t: (len(t.text), t.end_ms - t.start_ms))
        suggested = suggested_names[idx] if idx < len(suggested_names) else f"Speaker {idx + 1}"
        clusters.append(
            SpeakerCluster(
                speaker_id=speaker_id,
                suggested_name=suggested,
                segment_count=len(speaker_turns),
                total_duration_ms=total_ms,
                sample_text=sample.text,
                sample_start_ms=sample.start_ms,
                sample_end_ms=sample.end_ms,
                sample_frame_id=_pick_sample_frame_id(sample.start_ms, sample.end_ms, frames),
            )
        )
    return tuple(clusters)


class SingleSpeakerDiarizer:
    """Deterministic R1-Alpha strategy attributing all segments to one speaker."""

    diarizer_id = "single_speaker_v1"

    def diarize(
        self,
        *,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument | None = None,
        audio_path: Path | None = None,
        character_notes: str | None = None,
    ) -> SpeakerDiarizationResult:
        del audio_path
        frames = analysis.frames if analysis is not None else ()
        turns = [
            SpeakerTurn(
                segment_id=seg.id,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                speaker_id="spk_0",
                text=seg.text,
                confidence=1.0,
            )
            for seg in transcript.segments
        ]
        clusters = _build_clusters(
            turns,
            frames=frames,
            suggested_names=_parse_suggested_names(character_notes),
        )
        return SpeakerDiarizationResult(
            diarizer_id=self.diarizer_id,
            speakers=clusters,
            turns=tuple(turns),
        )


class PauseTurnDiarizer:
    """Zero-ML heuristic strategy splitting turns on pause gaps and shot changes."""

    diarizer_id = "pause_heuristic_v1"

    def __init__(self, *, pause_threshold_ms: int = 1200, max_speakers: int = 2) -> None:
        if pause_threshold_ms < 0:
            raise ValueError("pause_threshold_ms must be >= 0")
        if max_speakers < 1:
            raise ValueError("max_speakers must be >= 1")
        self._pause_threshold_ms = pause_threshold_ms
        self._max_speakers = max_speakers

    def diarize(
        self,
        *,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument | None = None,
        audio_path: Path | None = None,
        character_notes: str | None = None,
    ) -> SpeakerDiarizationResult:
        del audio_path
        frames = analysis.frames if analysis is not None else ()
        turns = self._assign_turns(transcript.segments, analysis)
        clusters = _build_clusters(
            turns,
            frames=frames,
            suggested_names=_parse_suggested_names(character_notes),
        )
        return SpeakerDiarizationResult(
            diarizer_id=self.diarizer_id,
            speakers=clusters,
            turns=tuple(turns),
        )

    def _assign_turns(
        self,
        segments: tuple[TranscriptSegment, ...],
        analysis: MediaAnalysisDocument | None,
    ) -> list[SpeakerTurn]:
        turns: list[SpeakerTurn] = []
        current_idx = 0
        prev_end_ms: int | None = None
        prev_shot: str | None = None
        for seg in segments:
            midpoint = (seg.start_ms + seg.end_ms) // 2
            shot_id = _shot_id_at(midpoint, analysis)
            if prev_end_ms is not None and self._max_speakers > 1:
                gap_ms = seg.start_ms - prev_end_ms
                shot_changed = (
                    prev_shot is not None and shot_id is not None and shot_id != prev_shot
                )
                shot_gap = shot_changed and gap_ms >= SHOT_CHANGE_MIN_GAP_MS
                if gap_ms >= self._pause_threshold_ms or shot_gap:
                    current_idx = (current_idx + 1) % self._max_speakers
            confidence = 0.75 if self._max_speakers > 1 else 1.0
            turns.append(
                SpeakerTurn(
                    segment_id=seg.id,
                    start_ms=seg.start_ms,
                    end_ms=seg.end_ms,
                    speaker_id=f"spk_{current_idx}",
                    text=seg.text,
                    confidence=confidence,
                )
            )
            prev_end_ms = seg.end_ms
            prev_shot = shot_id
        return turns


class StubSpeakerDiarizer:
    """Minimal deterministic stub for unit and vertical-slice tests."""

    diarizer_id = "stub"

    def diarize(
        self,
        *,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument | None = None,
        audio_path: Path | None = None,
        character_notes: str | None = None,
    ) -> SpeakerDiarizationResult:
        del analysis, audio_path, character_notes
        turns = tuple(
            SpeakerTurn(
                segment_id=seg.id,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                speaker_id="spk_0",
                text=seg.text,
                confidence=1.0,
            )
            for seg in transcript.segments
        )
        if not turns:
            return SpeakerDiarizationResult(diarizer_id=self.diarizer_id, speakers=(), turns=())
        total_ms = sum(max(0, t.end_ms - t.start_ms) for t in turns)
        cluster = SpeakerCluster(
            speaker_id="spk_0",
            suggested_name="Speaker 1",
            segment_count=len(turns),
            total_duration_ms=total_ms,
            sample_text=turns[0].text,
            sample_start_ms=turns[0].start_ms,
            sample_end_ms=turns[0].end_ms,
            sample_frame_id=None,
        )
        return SpeakerDiarizationResult(
            diarizer_id=self.diarizer_id,
            speakers=(cluster,),
            turns=turns,
        )


def build_diarizer(
    kind: DiarizerKind,
    *,
    pause_threshold_ms: int = 1200,
    max_speakers: int = 2,
) -> SpeakerDiarizationPort:
    """Factory returning the configured SpeakerDiarizationPort strategy."""
    if kind == "stub":
        return StubSpeakerDiarizer()
    if kind == "single_speaker":
        return SingleSpeakerDiarizer()
    if kind == "pause_heuristic":
        return PauseTurnDiarizer(
            pause_threshold_ms=pause_threshold_ms,
            max_speakers=max_speakers,
        )
    raise ValueError(f"Unsupported diarizer backend: {kind}")
