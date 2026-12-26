"""Shot grouping, bounded frame spooling, and sharpest-frame selection for Stage 4."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SampledFrame:
    timestamp_ms: int
    width: int
    height: int
    sharpness_score: float
    hist_diff: float
    spool_path: Path | None


def _group_shots(
    samples: list[SampledFrame],
    *,
    scene_threshold: float,
    min_shot_ms: int,
) -> list[list[SampledFrame]]:
    groups: list[list[SampledFrame]] = [[samples[0]]]
    for sample in samples[1:]:
        current_start = groups[-1][0].timestamp_ms
        is_cut = sample.hist_diff >= scene_threshold
        long_enough = (sample.timestamp_ms - current_start) >= min_shot_ms
        if is_cut and long_enough:
            groups.append([sample])
        else:
            groups[-1].append(sample)
    return groups


def _ordered_spooled_samples(group: list[SampledFrame]) -> list[SampledFrame]:
    return sorted(
        (item for item in group if item.spool_path is not None),
        key=lambda item: item.sharpness_score,
        reverse=True,
    )


def _find_prune_candidate(
    samples: list[SampledFrame],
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


def prune_spool_files(
    samples: list[SampledFrame],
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
        samples[weakest_idx] = SampledFrame(
            timestamp_ms=weakest.timestamp_ms,
            width=weakest.width,
            height=weakest.height,
            sharpness_score=weakest.sharpness_score,
            hist_diff=weakest.hist_diff,
            spool_path=None,
        )


def _round_robin_select(
    shot_meta: list[tuple[str, int, int, list[SampledFrame]]], max_frames: int
) -> dict[str, list[SampledFrame]]:
    """Take the sharpest frame from each shot in turn until ``max_frames`` are chosen."""
    selected: dict[str, list[SampledFrame]] = {shot_id: [] for shot_id, _, _, _ in shot_meta}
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
    return selected


def select_best_samples(
    samples: list[SampledFrame],
    *,
    scene_threshold: float,
    min_shot_ms: int,
    max_frames: int,
) -> list[tuple[str, int, int, list[SampledFrame]]]:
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
    selected = _round_robin_select(shot_meta, max_frames)
    return [
        (shot_id, start_ms, end_ms, sorted(selected[shot_id], key=lambda item: item.timestamp_ms))
        for shot_id, start_ms, end_ms, _ in shot_meta
    ]
