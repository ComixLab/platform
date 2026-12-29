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
   - On-demand re-export: `POST /v1/publications/{job_id}/exports` mints an `export_id` (`exp_` + 12 hex) and enqueues an EXPORT message carrying it (`202`, 503 if the enqueue fails, 409 if not composed or cancelled). The runner keeps one `StageRun` per stage, so messages with an `export_id` bypass it: they never open, fail or settle the pipeline job, and a lost re-export is only logged. Export status, deduplication and listing are defined in ADR-0020, which supersedes the `409`-while-pending contract below. Each export has its own manifest at `exports/{job}/export.{export_id}.v1.json` (deterministic, so a replay overwrites instead of forking); `GET /v1/jobs/{job_id}/exports/{export_id}` returns it (409 while pending, 404 for an invalid id) and covers pipeline exports too.
   - Downloads: `GET /v1/jobs/{job_id}/exports/{export_id}/files/{fmt}` returns a short-lived presigned GET URL (`COMIXLAB_EXPORT_DOWNLOAD_URL_TTL_S`, default 900) via the new `StoragePort.presign_download`; the API never proxies bytes. The API reads `COMIXLAB_MEDIA_EXPORTS_BUCKET` (default `cxl-exports-dev`).
   - Errors: `PublicationExportError.retryable` marks deterministic failures (`PublicationExportConfigError`: no pages, no formats, Playwright missing); the export stage maps those to `PermanentStageError` so they fail fast instead of being retried three times.

## Consequences

- All 10 pipeline stages (`validate` through `export`) are implemented end-to-end with resumable checkpoint handoffs and zero vendor coupling in `packages/core`.
- Dev `worker_render` can run with `COMIXLAB_EXPORTER_BACKEND=stub` on the existing worker image and switch to `playwright` once a dedicated Playwright+Chromium render image is added.

## Render image and embedded fonts (amendment)

- **Image:** `apps/worker/Dockerfile.render` (published as `ghcr.io/comixlab/comixlab-worker-render`) installs the pinned `playwright` (`render` dependency group, `uv sync --group render`), Chromium into `/opt/pw-browsers` at build time (no runtime downloads), and the fonts. Its defaults are `COMIXLAB_WORKER_POOL=render` and `COMIXLAB_EXPORTER_BACKEND=playwright`. Other images keep the `stub` default.
- **Fonts:** Comic Neue, Inter and Noto Sans Devanagari come from Debian packages. Baloo 2 has no bookworm package, so the build fetches a pinned `google/fonts` commit and verifies each file's git blob SHA-1.
- **Embedding:** `font_embed.py` finds each family used by the document typography and bubbles under `COMIXLAB_EXPORTER_FONT_DIRS` (default `/usr/share/fonts:/usr/share/fonts-comic-neue:/opt/fonts`) and inlines regular, bold, extra-bold, italic and variable faces as base64 `@font-face`, so `comic.html` in the ZIP is self-contained. The exporter awaits `document.fonts.ready` before rendering.
- **Fail fast:** a missing required family raises `FontNotFoundError` (`retryable = False`), so a misconfigured image fails the job once instead of exporting boxes. The `stub` backend needs no fonts.
- **Testing:** `COMIXLAB_EXPORTER_CHROMIUM_PATH` points Playwright at an existing Chrome/Chromium; the real-render test uses it (or macOS Chrome) and is skipped without one.

## Remaining prerequisites to run `playwright` in dev

> Update 2026-12-30: infra `main` now runs `playwright` on the dev render worker, so item 1 is done.

1. Infra must run the render job from `ghcr.io/comixlab/comixlab-worker-render` with more than the current 0.5 vCPU / 1Gi (infrastructure repo, after this image is published) and set `COMIXLAB_EXPORTER_BACKEND=playwright`.
2. The render identity needs `Storage Queue Data Message Sender` (Stage 9 enqueues Stage 10); granted in dev.
3. A first real dev export must be eyeballed for Hindi/Devanagari shaping and page count.
