"""Pure scoring, frame-selection, and scene-grouping helpers for Stage 6 story builders."""

from __future__ import annotations

import math

from packages.core.domain import (
    CandidateFrame,
    ShotBoundary,
    SpeakerTurn,
    StoryBeat,
    StorySignals,
    StoryTimeRange,
    TranscriptSegment,
)

MULTI_SPEAKER_MIN = 2
SUMMARY_MAX_CHARS = 80
SUMMARY_ELLIPSIS = "..."


def clamp_unit(value: float) -> float:
    """Clamp a score into [0.0, 1.0] rounded to 4 decimal places."""
    return round(max(0.0, min(1.0, value)), 4)


def segment_confidence(segment: TranscriptSegment | None, fallback: float) -> float:
    """Estimate beat confidence in [0.0, 1.0] from word probabilities or segment logprob."""
    if segment is None:
        return clamp_unit(fallback)
    if segment.words:
        mean_prob = sum(w.probability for w in segment.words) / len(segment.words)
        return clamp_unit(mean_prob)
    if segment.avg_logprob is not None:
        return clamp_unit(math.exp(max(-5.0, min(0.0, segment.avg_logprob))))
    if segment.no_speech_prob is not None:
        return clamp_unit(1.0 - segment.no_speech_prob)
    return clamp_unit(fallback)


def overlaps_any(start_ms: int, end_ms: int, ranges: tuple[StoryTimeRange, ...]) -> bool:
    """Return True if [start_ms, end_ms] overlaps any time range (point intervals included)."""
    return any(start_ms <= rng.end_ms and end_ms >= rng.start_ms for rng in ranges)


def filter_turns_by_signals(
    turns: tuple[SpeakerTurn, ...],
    signals: StorySignals,
) -> list[SpeakerTurn]:
    """Exclude turns overlapping must_exclude unless must_include explicitly protects them."""
    return [
        turn
        for turn in turns
        if overlaps_any(turn.start_ms, turn.end_ms, signals.must_include)
        or not overlaps_any(turn.start_ms, turn.end_ms, signals.must_exclude)
    ]


def select_candidate_frames(
    start_ms: int,
    end_ms: int,
    frames: tuple[CandidateFrame, ...],
    *,
    max_frames: int,
) -> tuple[str, ...]:
    """Pick up to max_frames frames for [start_ms, end_ms], prioritizing faces then sharpness."""
    if max_frames <= 0 or not frames:
        return ()
    in_window = [f for f in frames if start_ms <= f.timestamp_ms <= end_ms]
    if not in_window:
        midpoint = (start_ms + end_ms) // 2
        nearest = min(frames, key=lambda f: (abs(f.timestamp_ms - midpoint), f.timestamp_ms))
        return (nearest.frame_id,)
    ranked = sorted(
        in_window,
        key=lambda f: (len(f.faces) > 0, f.sharpness_score, -f.timestamp_ms),
        reverse=True,
    )
    chosen = sorted(ranked[:max_frames], key=lambda f: (f.timestamp_ms, f.frame_id))
    return tuple(f.frame_id for f in chosen)


def _has_shot_cut_between(
    prev_end_ms: int,
    next_start_ms: int,
    shots: tuple[ShotBoundary, ...],
) -> bool:
    """True if a shot starts within [prev_end_ms, next_start_ms], bounds included."""
    return any(prev_end_ms <= shot.start_ms <= next_start_ms for shot in shots)


def group_beats_into_scenes(
    beats: list[StoryBeat],
    shots: tuple[ShotBoundary, ...],
    *,
    pause_threshold_ms: int,
) -> list[list[StoryBeat]]:
    """Split chronological beats into scenes on long pauses or shot boundaries."""
    if not beats:
        return []
    groups: list[list[StoryBeat]] = [[beats[0]]]
    for beat in beats[1:]:
        prev = groups[-1][-1]
        gap = beat.start_ms - prev.end_ms
        cut = _has_shot_cut_between(prev.end_ms, beat.start_ms, shots)
        if gap >= pause_threshold_ms or cut:
            groups.append([beat])
        else:
            groups[-1].append(beat)
    return groups


def score_scene(
    beats: list[StoryBeat],
    frames_by_id: dict[str, CandidateFrame],
    must_include: tuple[StoryTimeRange, ...],
) -> tuple[float, str]:
    """Compute scene importance in [0.0, 1.0] and a concise human-readable reason."""
    if not beats:
        return 0.0, "empty scene"
    start_ms, end_ms = beats[0].start_ms, beats[-1].end_ms
    if overlaps_any(start_ms, end_ms, must_include):
        return 1.0, "must_include signal"
    speakers = {b.speaker for b in beats if b.speaker is not None}
    has_faces = any(
        bool(frames_by_id[fid].faces)
        for beat in beats
        for fid in beat.candidate_frames
        if fid in frames_by_id
    )
    score = 0.45
    reasons: list[str] = []
    if len(speakers) >= MULTI_SPEAKER_MIN:
        score += 0.25
        reasons.append("multi-speaker dialogue")
    elif speakers:
        score += 0.1
        reasons.append("character dialogue")
    else:
        reasons.append("narration")
    if has_faces:
        score += 0.15
        reasons.append("face frames")
    score += min(0.15, 0.03 * len(beats))
    return clamp_unit(score), ", ".join(reasons)


def summarize_scene(beats: list[StoryBeat], char_names: dict[str, str]) -> str:
    """Build a concise one-line summary from the scene's speakers and leading beat text."""
    if not beats:
        return ""
    lead = beats[0].original_text.strip()
    cut = SUMMARY_MAX_CHARS - len(SUMMARY_ELLIPSIS)
    snippet = f"{lead[:cut].rstrip()}{SUMMARY_ELLIPSIS}" if len(lead) > SUMMARY_MAX_CHARS else lead
    names = [char_names[b.speaker] for b in beats if b.speaker and b.speaker in char_names]
    unique_names = list(dict.fromkeys(names))
    if not unique_names:
        return snippet
    prefix = ", ".join(unique_names[:3])
    return f"{prefix}: {snippet}" if snippet else prefix
