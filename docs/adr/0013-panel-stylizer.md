# ADR-0013: Stage 8 Panel Stylizer (`comixlab.media.stylize`)

- **Status:** Accepted
- **Date:** 2026-12-27

## Context
Stage 7 (`comixlab.ai.plan-pages`, ADR-0012) produces an immutable `PagePlanDocument` v1.0 referencing candidate frame keys (`cxl-working-media-<env>`) and normalized `crop_box` coordinates for every comic panel. Before Stage 9 can composite pages with speech bubbles and export PDF/PNG/CBZ, each panel needs a smart-cropped, stylized JPEG stored in `cxl-panel-assets-<env>` with a durable manifest.

## Decision
1. **Port & Adapters (`PanelStylizerPort`):**
   - `packages/core/ports.py` defines `PanelStylizerPort` with `stylizer_id` and `stylize_panel(...) -> StylizedPanelAsset`.
   - `packages/adapters/panel_stylizer/` provides `OpenCVPanelStylizer` (default, lazy `cv2`/`numpy` import matching Stage 4 so the API and AI images remain OpenCV-free) and `StubPanelStylizer` (zero-dependency minimal JPEG for local tests).
2. **Deterministic CPU Style Presets (PRD CO6):**
   - `comic_ink` (default): bilateral cel-shading + adaptive-threshold ink outlines.
   - `halftone_pop`: HSV saturation boost + 4-level posterization + crisp Canny edges.
   - `clean`: face-preserving smart-crop and bounded resize baseline.
   - Panels with `frame_object_key=None` render a deterministic light-paper placeholder canvas (`is_placeholder=True`) so downstream compositing never fails on missing visual frames.
3. **Worker Pool & Storage Layout:**
   - Stage 8 runs on the **`media`** worker pool (`worker-media` already bundles OpenCV).
   - Companion Azure Storage Queue: `comixlab-media-stylize` (KEDA-scaled on `worker-media`).
   - Stylized panel JPEGs are uploaded to `cxl-panel-assets-<env>` at `<ws>/<prj>/panels/<job_id>/<panel_id>.<token>.jpg`.
   - Manifest `StylizedPanelsDocument` v1.0 (`packages/schemas/stylized_panels.v1.json`) is uploaded to `cxl-story-documents-<env>` at `<ws>/<prj>/stylized/<job_id>/stylized.<token>.v1.json`.
4. **Handoff, Terminal Stage & API:**
   - Stage 7 (`_plan_pages`) hands off to Stage 8 (`StageHandoff.stylize`).
   - Stage 8 (`_stylize`) becomes `TERMINAL_STAGE = StageName.STYLIZE` and marks the job `succeeded` until Stage 9 (`compose`) lands.
   - `GET /v1/jobs/{job_id}/stylized-panels` serves `StylizedPanelsResponse` (404 wrong/missing tenant, 409 not stylized yet, 500 invalid/missing/corrupt artifact).

## Consequences
- Zero-cost CPU-only stylization fits the `$0 Dev Stack` with no GPU or external API calls.
- Future GPU/diffusion stylizer backends can plug into `PanelStylizerPort` without touching core domain or worker orchestration.
- Stage 8 validates both `page_plan_key` (`page-plans`) and every `frame_object_key` (`working/<job_id>/frames/<leaf>`) against the job's tenant prefix before downloading from R2.
