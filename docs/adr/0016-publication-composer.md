# ADR-0016: Stage 9 Publication Composer (`comixlab.render.compose`)

- **Status:** Accepted
- **Date:** 2026-12-28
- **Scope:** Stage 9 (`comixlab.render.compose`), `PublicationComposerPort`, `PublicationDocument` v1.0, `worker-render` pool, and `GET /v1/jobs/{id}/publication`.

## Context

Stages 7 (`comixlab.ai.plan-pages`) and 8 (`comixlab.media.stylize`) produce two separate artifacts:
1. `PagePlanDocument` v1.0 — normalized page layouts, panel reading order, and speech/caption bubbles.
2. `StylizedPanelsDocument` v1.0 — cropped, comic-stylized JPEG assets stored in `cxl-panel-assets-dev`.

Before Stage 10 (`comixlab.render.export`) can render print/screen PDFs, PNGs, and ZIPs — and before the interactive React editor can apply `EditOperation`s — the pipeline needs a single, immutable, versioned draft document that fuses page geometry, stylized panel object keys, physical canvas dimensions, and multilingual typography metadata.

## Decision

1. **Hexagonal Port (`PublicationComposerPort`)**:
   - Defined in `packages/core/ports.py` and implemented in `packages/adapters/publication_composer/` (`ComicPublicationComposer` for production/dev, `StubPublicationComposer` for tests).
   - Pure Python, deterministic, and independent of Playwright or browser runtimes so Stage 9 runs quickly and cheaply in the `render` worker pool (`COMIXLAB_WORKER_POOL=render`).
2. **Versioned Contract (`PublicationDocument` v1.0 / `packages/schemas/publication.v1.json`)**:
   - Carries `publication_id` (`pub_<job_id>`), `revision_id` (`rev_1`), `format: "comic"`, `page_spec` (`a4_portrait`, `us_comic`, `square`, `webtoon_strip` with pixel dimensions, DPI, margins, gutters, and bleed; margin and gutter are the Stage 7 grid ratios `PAGE_MARGIN_RATIO`/`PANEL_GAP_RATIO`, and panel `frame` is the Stage 7 `box` projected straight onto the page pixels without re-applying them), `typography` (`Comic Neue` for Latin, `Baloo 2` for Devanagari/Hinglish, `Inter` for captions), and `pages` with pixel-resolved panel `frame` rectangles (`PixelRect`) and per-bubble `script` (`latin | devanagari | mixed`), `tail_direction`, and `font_family`.
   - Stored in `cxl-story-documents-dev` under `<workspace_id>/<project_id>/publications/<job_id>/publication.<token>.v1.json`.
3. **Pipeline Handoff & Terminal Stage**:
   - Stage 8 (`_stylize`) checkpoints `stylized_key` and hands off `(page_plan_key, stylized_key)` to `StageName.COMPOSE` (`comixlab-render-compose`), with resume support registered in `apps/worker/handoff.py`.
   - `TERMINAL_STAGE` moves from `StageName.STYLIZE` to `StageName.COMPOSE` until Stage 10 (`comixlab.render.export`) lands.
4. **Tenant-Scoped Read API**:
   - `GET /v1/jobs/{job_id}/publication` returns `PublicationResponse` (`200`), `409` before Stage 9 completes, `404` for unknown or foreign-workspace jobs, and `500` if the stored artifact key is invalid, missing, or corrupt.

## Consequences

- Stage 10 (`comixlab.render.export`) and the interactive editor share one canonical `PublicationDocument` v1.0 contract, ensuring editor/export parity for English, Hindi (Devanagari), and Hinglish typography.
- The `render` worker pool (`caj-comixlab-worker-render-dev`) can now scale independently from `worker-media` and `worker-ai` on `comixlab-render-compose`.
