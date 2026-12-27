"""Stage 7 PagePlannerPort strategy adapters (heuristic, single_page, stub)."""

from __future__ import annotations

from typing import Literal

from packages.adapters.page_planner.assembly import (
    assemble_pages,
    flatten_beats,
    partition_pages,
    select_beats,
)
from packages.core.domain import (
    MediaAnalysisDocument,
    PagePlanDocument,
    PagePlanResult,
    PlannedPage,
    StoryDocument,
)
from packages.core.ports import PagePlannerPort

PagePlannerBackend = Literal["stub", "single_page", "heuristic"]


def _make_result(
    *,
    planner_id: str,
    job_id: str,
    workspace_id: str,
    project_id: str,
    story_key: str,
    analysis_key: str,
    target_pages: int | None,
    pages: tuple[PlannedPage, ...],
) -> PagePlanResult:
    doc = PagePlanDocument(
        job_id=job_id,
        workspace_id=workspace_id,
        project_id=project_id,
        story_key=story_key,
        analysis_key=analysis_key,
        planner_id=planner_id,
        target_pages=target_pages,
        pages=pages,
    )
    return PagePlanResult(planner_id=planner_id, document=doc)


class HeuristicPagePlanner:
    """Balances panels across pages, honors target_pages & must_include, and avoids faces."""

    def __init__(self, *, max_panels_per_page: int = 6, max_bubble_chars: int = 120) -> None:
        self._max_panels_per_page = max(1, max_panels_per_page)
        self._max_bubble_chars = max(20, max_bubble_chars)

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
        entries = select_beats(
            flatten_beats(story),
            target_pages=target_pages,
            max_panels_per_page=self._max_panels_per_page,
        )
        groups = partition_pages(
            entries, target_pages=target_pages, max_panels_per_page=self._max_panels_per_page
        )
        pages = assemble_pages(groups, analysis, max_bubble_chars=self._max_bubble_chars)
        return _make_result(
            planner_id="heuristic",
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            story_key=story_key,
            analysis_key=analysis_key,
            target_pages=target_pages,
            pages=pages,
        )


class SinglePagePlanner:
    """Baseline strategy placing all selected panels onto one page for eval comparison."""

    def __init__(self, *, max_bubble_chars: int = 120) -> None:
        self._max_bubble_chars = max(20, max_bubble_chars)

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
        entries = flatten_beats(story)
        pages = assemble_pages(
            [entries] if entries else [], analysis, max_bubble_chars=self._max_bubble_chars
        )
        return _make_result(
            planner_id="single_page",
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            story_key=story_key,
            analysis_key=analysis_key,
            target_pages=target_pages,
            pages=pages,
        )


class StubPagePlanner:
    """Minimal deterministic page planner for unit tests and local CI."""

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
        entries = flatten_beats(story)[:4]
        pages = assemble_pages([entries] if entries else [], analysis, max_bubble_chars=120)
        return _make_result(
            planner_id="stub",
            job_id=job_id,
            workspace_id=workspace_id,
            project_id=project_id,
            story_key=story_key,
            analysis_key=analysis_key,
            target_pages=target_pages,
            pages=pages,
        )


def build_page_planner(
    backend: PagePlannerBackend,
    *,
    max_panels_per_page: int = 6,
    max_bubble_chars: int = 120,
) -> PagePlannerPort:
    """Construct the configured PagePlannerPort strategy."""
    if backend == "stub":
        return StubPagePlanner()
    if backend == "single_page":
        return SinglePagePlanner(max_bubble_chars=max_bubble_chars)
    return HeuristicPagePlanner(
        max_panels_per_page=max_panels_per_page,
        max_bubble_chars=max_bubble_chars,
    )
