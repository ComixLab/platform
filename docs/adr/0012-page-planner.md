# ADR-0012: Stage 7 Page Planner (`comixlab.ai.plan-pages`)

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** ComixLab Platform Engineering

## Context

Stage 6 (`comixlab.ai.build-story`, ADR-0011) produces a format-neutral `StoryDocument v1.0` containing ranked scenes, dialogue beats (with verbatim `original_text` and candidate frame IDs), confirmed characters, and editorial `must_include` / `must_exclude` signals. Stage 4 (`comixlab.media.analyze`, ADR-0008) provides `analysis.v1.json` with candidate frame object keys, image dimensions, sharpness scores, and face bounding boxes.

Stage 7 (`comixlab.ai.plan-pages`) must convert `StoryDocument v1.0` + `MediaAnalysisDocument v1.0` into a deterministic **PagePlanDocument v1.0** (`packages/schemas/page_plan.v1.json`) that satisfies R1-Alpha composition requirements CO1–CO5:
- Select panels to fit an optional target page count (`target_pages`) while honoring `must_include` beats and scene importance without padding sparse content into empty pages (CO1).
- Condense dialogue to comic bubble length while preserving `original_text` verbatim for English, Hindi (Devanagari/Roman), and Hinglish (CO2).
- Emit normalized page layouts (`box`) and sequential `reading_order` so printable pages and vertical scroll share one source plan (CO3).
- Compute face-preserving `crop_box` hints and face-avoiding bubble anchors (CO4), plus bubble kind classification (`speech`, `thought`, `shout`, `whisper`, `caption`, `sfx`) (CO5).

## Decision

1. **Hexagonal Port & Strategy Pattern (`PagePlannerPort`):**
   - Define `PagePlannerPort` in `packages/core/ports.py` and pure domain models (`PagePlanDocument`, `PlannedPage`, `PlannedPanel`, `PlannedBubble`, `NormalizedRect`, `page_plan_to_dict`) in `packages/core/domain/page_plan.py`.
   - Ship three deterministic, zero-cost CPU strategies in `packages/adapters/page_planner/` selectable via `COMIXLAB_PAGE_PLANNER_BACKEND`:
     - `heuristic` (default): selects beats respecting `must_include` (always preserving all protected `must_include` beats, expanding page count if they exceed `target_pages * max_panels_per_page`) and scene `importance`, balances panels across named templates (`splash_1`, `two_stack_2`, `three_tier_3`, `grid_2x2_4`, `asym_5`, `grid_2x3_6`, or dynamic grids), computes face-preserving `crop_box`es, places bubbles at the anchor minimizing face/bubble overlap, and condenses dialogue on word boundaries.
     - `single_page`: baseline strategy placing all beats onto one page for eval comparison.
     - `stub`: minimal deterministic strategy (up to 4 panels on 1 page) for unit tests and local CI.
   - **Eval-then-prune policy:** Keep `heuristic` and `single_page` side by side until R1-Alpha layout/condensation evals compare them against an LLM-assisted page planner; prune the losing baseline afterward.

2. **Stage 6 -> Stage 7 Handoff & Terminal Stage:**
   - Stage 6 (`_build_story`) now enqueues `StageName.PLAN_PAGES` (`comixlab-ai-plan-pages`) via `StageHandoff.plan_pages(job, story_key, analysis_key)` with idempotency key `<job_id>:plan-pages` and leaves `job.state = RUNNING`.
   - Stage 7 (`_plan_pages`) becomes `TERMINAL_STAGE = StageName.PLAN_PAGES`, writes an immutable artifact at `<workspace_id>/<project_id>/page-plans/<job_id>/page_plan.<token>.v1.json` in `cxl-story-documents-<env>`, sets `stage_run.output_key`, and transitions the job to `SUCCEEDED`.

3. **Read API (`GET /v1/jobs/{job_id}/page-plan`):**
   - Expose `GET /v1/jobs/{job_id}/page-plan` returning `PagePlanResponse` (`404` unknown/other-tenant job, `409` before Stage 7 finishes, `500` invalid key / missing blob / corrupt artifact).

4. **Worker Pool Placement:**
   - Route `StageName.PLAN_PAGES` to `COMIXLAB_WORKER_POOL=ai` (and `all`) so `worker-ai` drains `comixlab-ai-transcribe`, `comixlab-ai-identify-speakers`, `comixlab-ai-build-story`, and `comixlab-ai-plan-pages` with zero extra Container App Jobs or cost.

## Consequences

- **Zero extra runtime cost:** Runs deterministically on CPU inside existing `worker-ai`; swapping in an LLM-backed `PagePlannerPort` adapter later requires zero changes to `packages/core`, worker handlers, or API routes.
- **Companion infra change required:** `ComixLab/infrastructure` must add `"comixlab-ai-plan-pages"` to `storage_queues` and `worker_ai`'s KEDA queue triggers.
- **Downstream Stage 8 (`stylize`) readiness:** Every `PlannedPanel` already carries `frame_object_key`, `alternate_frame_ids`, and `crop_box` so Stage 8 (`comixlab.media.stylize`) can apply smart crops and OpenCV comic filters directly from `page_plan.<token>.v1.json`.
