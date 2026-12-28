# ADR-0017: Stage 10 Publication Exporter (Shared HTML/CSS/SVG + Playwright)

- **Status:** Accepted
- **Date:** 2026-12-28
- **Stage:** Stage 10 (`comixlab.render.export`)

## Context

Stage 9 (`comixlab.render.compose`, ADR-0016) produces a versioned, editable `PublicationDocument` v1.0 combining page geometry, stylized panel assets, and multi-script speech/thought/caption/SFX bubbles (`Comic Neue`, `Baloo 2`, `Inter`). Stage 10 must render that document into downloadable **PDF**, **PNG**, and **ZIP** bundles stored in `cxl-exports-<env>`, with identical typography and Hindi/Devanagari conjunct (matra) shaping between the interactive editor and server-side export.

## Decision

1. **Hexagonal Port (`PublicationExporterPort`):**
   - Defined in `packages/core/render_ports.py` (re-exported from `packages/core/ports.py`) with frozen value objects `ExportRequest`, `RenderedExportFile`, `ExportRenderResult`, and `ExportDocument` v1.0 (`packages/core/domain/export.py`, `packages/schemas/export.v1.json`).
   - Core stays 100% free of browser or vendor SDK imports.
2. **Shared HTML5/CSS/SVG Renderer (`packages/adapters/publication_exporter/html_renderer.py`):**
   - Renders `PublicationDocument` + base64-embedded stylized panel JPEGs into self-contained HTML5/CSS/SVG pages.
   - HTML/CSS handles multi-line text wrapping, `@page` print sizing, and Devanagari conjunct shaping; inline SVG renders vector bubble shapes and directional tails. All user/transcript text is escaped via `html.escape`.
3. **Swappable Exporter Backends (`COMIXLAB_EXPORTER_BACKEND=playwright|stub`):**
   - `PlaywrightPublicationExporter` (`playwright/chromium-v1`, opt-in): lazily imports `playwright.sync_api` and drives headless Chromium to emit multi-page PDF (`page.pdf`), per-page PNG screenshots, and a ZIP bundle (`comic.html`, `publication.v1.json`, `pages/page-NNN.png`).
   - `StubPublicationExporter` (`stub/export-v1`, **default**): runs the same HTML/CSS/SVG renderer and emits structurally valid PDF/PNG/ZIP placeholder bytes (blank pages, 16x16 PNGs, not real renders) without Chromium for fast unit tests, CI, and dev environments before a Playwright container image is published. The default is `stub` because the shipped worker image has no Playwright, Chromium or fonts; a passing stub run does not prove export quality.
   - Print layout: pages are laid out in composer pixels but `@page` is physical, so the print stylesheet applies `zoom: 96/dpi` to each page. Without it a 300 dpi page overflows a physical sheet and the PDF paginates wrongly.
4. **Pipeline Completion & On-Demand API:**
   - Stage 9 (`COMPOSE`) hands off to Stage 10 (`EXPORT`) on `comixlab-render-export`, drained by `COMIXLAB_WORKER_POOL=render` (`(StageName.COMPOSE, StageName.EXPORT)`).
   - `TERMINAL_STAGE` moves to `StageName.EXPORT`, marking the job `succeeded` upon manifest upload.
   - `GET /v1/jobs/{job_id}/export` returns the `ExportDocument` v1.0 manifest. The PNG artifact holds page 1 only (`page_count: 1`); per-page PNGs live in the ZIP.
   - On-demand re-export (`POST /v1/publications/{id}/exports`, in TECHNICAL_DESIGN) is **deferred**: the runner keeps one `StageRun` per stage, so a second EXPORT message for the same job is skipped as already settled. It needs its own export record and key, and lands in a later PR.

## Consequences

- All 10 pipeline stages (`validate` through `export`) are implemented end-to-end with resumable checkpoint handoffs and zero vendor coupling in `packages/core`.
- Dev `worker_render` can run with `COMIXLAB_EXPORTER_BACKEND=stub` on the existing worker image and switch to `playwright` once a dedicated Playwright+Chromium render image is added.

## Prerequisites to enable the `playwright` backend

1. A dedicated render image with a pinned Playwright, Chromium and the fonts above, sized beyond the current 0.5 vCPU / 1Gi render job.
2. Fonts embedded as base64 `@font-face` (and `document.fonts.ready` awaited) so Latin and Devanagari text does not fall back silently; `docs/LICENSES.md` entries moved from "Pending spike" to approved.
3. A real-Chromium test run in CI (`tests/unit/test_export_adapter.py::test_real_chromium_pdf_has_one_sheet_per_publication_page` runs when `playwright` is installed).
4. The render identity needs `Storage Queue Data Message Sender` (Stage 9 enqueues Stage 10); see the infrastructure README.
