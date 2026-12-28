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
   - `PlaywrightPublicationExporter` (`playwright/chromium-v1`, default): lazily imports `playwright.sync_api` and drives headless Chromium to emit multi-page PDF (`page.pdf`), per-page PNG screenshots, and a ZIP bundle (`comic.html`, `publication.v1.json`, `pages/page-NNN.png`).
   - `StubPublicationExporter` (`stub/export-v1`): runs the same HTML/CSS/SVG renderer and emits structurally valid deterministic PDF/PNG/ZIP bytes without Chromium for fast unit tests, CI, and dev environments before a Playwright container image is published.
4. **Pipeline Completion & On-Demand API:**
   - Stage 9 (`COMPOSE`) hands off to Stage 10 (`EXPORT`) on `comixlab-render-export`, drained by `COMIXLAB_WORKER_POOL=render` (`(StageName.COMPOSE, StageName.EXPORT)`).
   - `TERMINAL_STAGE` moves to `StageName.EXPORT`, marking the job `succeeded` upon manifest upload.
   - `GET /v1/jobs/{job_id}/export` returns the `ExportDocument` v1.0 manifest; `POST /v1/publications/{job_id}/exports` enqueues an async on-demand export (`202 Accepted`) for custom `formats` (`pdf`, `png`, `zip`) and `target` (`print` | `screen`).

## Consequences

- All 10 pipeline stages (`validate` through `export`) are implemented end-to-end with resumable checkpoint handoffs and zero vendor coupling in `packages/core`.
- Dev `worker_render` can run with `COMIXLAB_EXPORTER_BACKEND=stub` on the existing worker image and switch to `playwright` once a dedicated Playwright+Chromium render image is added.
