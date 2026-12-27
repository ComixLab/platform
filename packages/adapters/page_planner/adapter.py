"""Stage 7 PagePlannerPort strategy adapters (heuristic, single_page, stub)."""

from __future__ import annotations

from typing import Literal

from packages.adapters.page_planner.assembly import (
    BeatEntry,
    assemble_pages,
    flatten_beats,
    partition_pages,
    select_beats,
)
from packages.core.domain import (
    MediaAnalysisDocument,
    PagePlanDocument,
    PagePlanResult,
    StoryDocument,
)
from packages.core.domain.page_plan import (
    DEFAULT_MAX_BUBBLE_CHARS,
    DEFAULT_MAX_PANELS_PER_PAGE,
    MIN_BUBBLE_CHARS,
)
from packages.core.ports import PagePlannerPort

PagePlannerBackend = Literal["stub", "single_page", "heuristic"]
STUB_MAX_PANELS = 4


class _BasePagePlanner:
    """Template: subclasses choose beat groups; this class builds and wraps the document."""

    planner_id: str

    def __init__(
        self,
        *,
        max_panels_per_page: int = DEFAULT_MAX_PANELS_PER_PAGE,
        max_bubble_chars: int = DEFAULT_MAX_BUBBLE_CHARS,
    ) -> None:
        self._max_panels_per_page = max(1, max_panels_per_page)
        self._max_bubble_chars = max(MIN_BUBBLE_CHARS, max_bubble_chars)

    def _group_beats(self, story: StoryDocument, target_pages: int | None) -> list[list[BeatEntry]]:
        raise NotImplementedError

    def plan(
        self,
        *,
        job_id: str,
        workspace_id: str,
        project_id: str,
        story_key: str,
        analysis_key: str,
        story: StoryDocument,
        analysis: MediaAnalysisDocument,
        target_pages: int | None = None,
    ) -> PagePlanResult:
        """Group beats with this strategy, lay out panels/bubbles, and return the document."""
        groups = self._group_beats(story, target_pages)
        pages = assemble_pages(groups, analysis, max_bubble_chars=self._max_bubble_chars)
        document = PagePlanDocument(
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            story_key=story_key,
            analysis_key=analysis_key,
            planner_id=self.planner_id,
            target_pages=target_pages,
            pages=pages,
        )
        return PagePlanResult(planner_id=self.planner_id, document=document)


class HeuristicPagePlanner(_BasePagePlanner):
    """Balances panels across pages, honors target_pages & must_include, and avoids faces."""

    planner_id = "heuristic"

    def _group_beats(self, story: StoryDocument, target_pages: int | None) -> list[list[BeatEntry]]:
        entries = select_beats(
            flatten_beats(story),
            target_pages=target_pages,
            max_panels_per_page=self._max_panels_per_page,
        )
        return partition_pages(
            entries, target_pages=target_pages, max_panels_per_page=self._max_panels_per_page
        )


class SinglePagePlanner(_BasePagePlanner):
    """Baseline strategy placing all selected panels onto one page for eval comparison."""

    planner_id = "single_page"

    def _group_beats(self, story: StoryDocument, target_pages: int | None) -> list[list[BeatEntry]]:
        entries = flatten_beats(story)
        return [entries] if entries else []


class StubPagePlanner(_BasePagePlanner):
    """Minimal deterministic page planner for unit tests and local CI."""

    planner_id = "stub"

    def _group_beats(self, story: StoryDocument, target_pages: int | None) -> list[list[BeatEntry]]:
        entries = flatten_beats(story)[:STUB_MAX_PANELS]
        return [entries] if entries else []


_PLANNERS: dict[str, type[_BasePagePlanner]] = {
    "stub": StubPagePlanner,
    "single_page": SinglePagePlanner,
    "heuristic": HeuristicPagePlanner,
}


def build_page_planner(
    backend: PagePlannerBackend,
    *,
    max_panels_per_page: int = DEFAULT_MAX_PANELS_PER_PAGE,
    max_bubble_chars: int = DEFAULT_MAX_BUBBLE_CHARS,
) -> PagePlannerPort:
    """Construct the configured PagePlannerPort strategy."""
    return _PLANNERS[backend](
        max_panels_per_page=max_panels_per_page, max_bubble_chars=max_bubble_chars
    )
