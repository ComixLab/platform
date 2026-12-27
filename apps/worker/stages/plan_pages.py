"""Stage 7 (`comixlab.ai.plan-pages`): select panels, condense bubbles, and plan comic layouts."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from apps.worker.stages.artifact_parsing import parse_analysis, parse_story
from apps.worker.stages.common import (
    download_json_object,
    require_artifact_key,
    sha256_files,
    upload_json_document,
)
from packages.core.domain import (
    MediaAnalysisDocument,
    PagePlanResult,
    StageMessage,
    StoryDocument,
    page_plan_to_dict,
)
from packages.core.errors import PermanentStageError
from packages.core.ports import PagePlannerPort, StoragePort


@dataclass(frozen=True)
class PlanPagesResult:
    """Summary returned after persisting an immutable PagePlanDocument v1.0 artifact."""

    page_plan_key: str
    cache_key: str
    planner_id: str
    page_count: int
    panel_count: int
    bubble_count: int


def _parse_target_pages(raw: Any, default_target_pages: int | None) -> int | None:
    val = default_target_pages if raw is None else raw
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int) or val < 1:
        raise PermanentStageError(f"Invalid target_pages: {val!r}")
    return val


def _compute_cache_key(paths: tuple[Path, ...], target_pages: int | None) -> str:
    return sha256_files(paths, f"target_pages={target_pages}", "page_plan:v1")


def _load_inputs(
    message: StageMessage,
    *,
    storage: StoragePort,
    story_bucket: str,
    work_dir: Path,
) -> tuple[str, str, StoryDocument, MediaAnalysisDocument, tuple[Path, ...]]:
    story_key = require_artifact_key(message, "story_key", "stories")
    analysis_key = require_artifact_key(message, "analysis_key", "analysis")
    paths = (work_dir / "story.json", work_dir / "analysis.json")
    s_raw = download_json_object(storage, bucket=story_bucket, key=story_key, dest=paths[0])
    a_raw = download_json_object(storage, bucket=story_bucket, key=analysis_key, dest=paths[1])
    return story_key, analysis_key, parse_story(s_raw), parse_analysis(a_raw), paths


def _summarize(page_plan_key: str, cache_key: str, planned: PagePlanResult) -> PlanPagesResult:
    pages = planned.document.pages
    return PlanPagesResult(
        page_plan_key=page_plan_key,
        cache_key=cache_key,
        planner_id=planned.planner_id,
        page_count=len(pages),
        panel_count=sum(len(page.panels) for page in pages),
        bubble_count=sum(len(panel.bubbles) for page in pages for panel in page.panels),
    )


def run_plan_pages_stage(
    message: StageMessage,
    *,
    storage: StoragePort,
    page_planner: PagePlannerPort,
    story_bucket: str,
    default_target_pages: int | None = None,
) -> PlanPagesResult:
    """Download StoryDocument and MediaAnalysis, plan comic pages, and upload page_plan JSON."""
    target_pages = _parse_target_pages(message.payload.get("target_pages"), default_target_pages)
    ws, prj, job = message.workspace_id, message.project_id, message.job_id
    page_plan_key = f"{ws}/{prj}/page-plans/{job}/page_plan.{uuid4().hex[:12]}.v1.json"
    with tempfile.TemporaryDirectory(prefix="cxl_plan_") as tmp_dir:
        work_dir = Path(tmp_dir)
        story_key, analysis_key, story, analysis, paths = _load_inputs(
            message, storage=storage, story_bucket=story_bucket, work_dir=work_dir
        )
        cache_key = _compute_cache_key(paths, target_pages)
        planned = page_planner.plan(
            job_id=job,
            workspace_id=ws,
            project_id=prj,
            story_key=story_key,
            analysis_key=analysis_key,
            story=story,
            analysis=analysis,
            target_pages=target_pages,
        )
        upload_json_document(
            storage,
            bucket=story_bucket,
            object_key=page_plan_key,
            document=page_plan_to_dict(planned.document),
            work_dir=work_dir,
        )
    return _summarize(page_plan_key, cache_key, planned)
