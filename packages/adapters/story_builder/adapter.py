"""Stage 6 StoryBuilderPort strategy adapters (heuristic, single_scene, stub)."""

from __future__ import annotations

from typing import Literal

from packages.adapters.story_builder.scoring import (
    filter_turns_by_signals,
    group_beats_into_scenes,
    score_scene,
    segment_confidence,
    select_candidate_frames,
    summarize_scene,
)
from packages.core.domain import (
    MediaAnalysisDocument,
    SpeakerDocument,
    SpeakerTurn,
    StoryBeat,
    StoryBuildResult,
    StoryDocument,
    StoryScene,
    StorySignals,
    StorySource,
    TranscriptDocument,
)
from packages.core.domain.story import (
    DEFAULT_MAX_FRAMES_PER_BEAT,
    DEFAULT_SCENE_PAUSE_MS,
    STUB_MAX_FRAMES_PER_BEAT,
)
from packages.core.ports import StoryBuilderPort

StoryBuilderBackend = Literal["stub", "single_scene", "heuristic"]


def _build_beats(
    *,
    turns: list[SpeakerTurn],
    transcript: TranscriptDocument,
    analysis: MediaAnalysisDocument,
    speakers: SpeakerDocument,
    max_frames_per_beat: int,
) -> list[StoryBeat]:
    mapping_by_speaker = {m.speaker_id: m.character_id for m in speakers.mappings}
    segments_by_id = {seg.id: seg for seg in transcript.segments}
    beats: list[StoryBeat] = []
    for idx, turn in enumerate(turns, start=1):
        segment = segments_by_id.get(turn.segment_id)
        text = segment.text if segment is not None else turn.text
        frames = select_candidate_frames(
            turn.start_ms,
            turn.end_ms,
            analysis.frames,
            max_frames=max_frames_per_beat,
        )
        beats.append(
            StoryBeat(
                id=f"beat_{idx:03d}",
                start_ms=max(0, turn.start_ms),
                end_ms=max(turn.start_ms, turn.end_ms),
                speaker=mapping_by_speaker.get(turn.speaker_id),
                original_text=text,
                language=transcript.language,
                confidence=segment_confidence(segment, turn.confidence),
                candidate_frames=frames,
            )
        )
    return beats


def _sorted_turns(speakers: SpeakerDocument) -> tuple[SpeakerTurn, ...]:
    return tuple(sorted(speakers.turns, key=lambda t: (t.start_ms, t.end_ms, t.segment_id)))


def _assemble_document(
    *,
    source_id: str,
    transcript: TranscriptDocument,
    analysis: MediaAnalysisDocument,
    speakers: SpeakerDocument,
    signals: StorySignals,
    groups: list[list[StoryBeat]],
) -> StoryDocument:
    duration_ms = max(0, transcript.duration_ms, analysis.duration_ms)
    frames_by_id = {f.frame_id: f for f in analysis.frames}
    char_names = {c.id: c.name for c in speakers.characters}
    scenes: list[StoryScene] = []
    for idx, group in enumerate(groups, start=1):
        importance, reason = score_scene(group, frames_by_id, signals.must_include)
        scenes.append(
            StoryScene(
                id=f"scene_{idx:03d}",
                summary=summarize_scene(group, char_names),
                importance=importance,
                reason=reason,
                beats=tuple(group),
            )
        )
    return StoryDocument(
        source=StorySource(id=source_id, duration_ms=duration_ms),
        characters=speakers.characters,
        signals=signals,
        scenes=tuple(scenes),
    )


class _BaseStoryBuilder:
    """Template: subclasses choose how beats group into scenes; the pipeline is shared."""

    builder_id: str

    def __init__(self, *, max_frames_per_beat: int = DEFAULT_MAX_FRAMES_PER_BEAT) -> None:
        self._max_frames_per_beat = max_frames_per_beat

    def _group(
        self, beats: list[StoryBeat], analysis: MediaAnalysisDocument
    ) -> list[list[StoryBeat]]:
        raise NotImplementedError

    def build(
        self,
        *,
        source_id: str,
        transcript: TranscriptDocument,
        analysis: MediaAnalysisDocument,
        speakers: SpeakerDocument,
        signals: StorySignals | None = None,
    ) -> StoryBuildResult:
        """Filter turns by signals, build beats, group them into scenes, and assemble."""
        active_signals = signals or StorySignals()
        turns = filter_turns_by_signals(_sorted_turns(speakers), active_signals)
        beats = _build_beats(
            turns=turns,
            transcript=transcript,
            analysis=analysis,
            speakers=speakers,
            max_frames_per_beat=self._max_frames_per_beat,
        )
        doc = _assemble_document(
            source_id=source_id,
            transcript=transcript,
            analysis=analysis,
            speakers=speakers,
            signals=active_signals,
            groups=self._group(beats, analysis),
        )
        return StoryBuildResult(builder_id=self.builder_id, document=doc)


class HeuristicStoryBuilder(_BaseStoryBuilder):
    """Groups beats into scenes by pause/shot cuts and ranks frames by face & sharpness."""

    builder_id = "heuristic"

    def __init__(
        self,
        *,
        scene_pause_ms: int = DEFAULT_SCENE_PAUSE_MS,
        max_frames_per_beat: int = DEFAULT_MAX_FRAMES_PER_BEAT,
    ) -> None:
        super().__init__(max_frames_per_beat=max_frames_per_beat)
        self._scene_pause_ms = scene_pause_ms

    def _group(
        self, beats: list[StoryBeat], analysis: MediaAnalysisDocument
    ) -> list[list[StoryBeat]]:
        return group_beats_into_scenes(
            beats, analysis.shots, pause_threshold_ms=self._scene_pause_ms
        )


class SingleSceneStoryBuilder(_BaseStoryBuilder):
    """Baseline strategy placing all non-excluded beats into a single scene."""

    builder_id = "single_scene"

    def _group(
        self, beats: list[StoryBeat], analysis: MediaAnalysisDocument
    ) -> list[list[StoryBeat]]:
        return [beats] if beats else []


class StubStoryBuilder(SingleSceneStoryBuilder):
    """Deterministic minimal story builder for unit tests and local CI."""

    builder_id = "stub"

    def __init__(self) -> None:
        super().__init__(max_frames_per_beat=STUB_MAX_FRAMES_PER_BEAT)


def build_story_builder(
    backend: StoryBuilderBackend,
    *,
    scene_pause_ms: int = DEFAULT_SCENE_PAUSE_MS,
    max_frames_per_beat: int = DEFAULT_MAX_FRAMES_PER_BEAT,
) -> StoryBuilderPort:
    """Construct the configured StoryBuilderPort strategy."""
    if backend == "stub":
        return StubStoryBuilder()
    if backend == "single_scene":
        return SingleSceneStoryBuilder(max_frames_per_beat=max_frames_per_beat)
    return HeuristicStoryBuilder(
        scene_pause_ms=scene_pause_ms,
        max_frames_per_beat=max_frames_per_beat,
    )
