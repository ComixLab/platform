---
name: comixlab-web
description: ComixLab R1-Alpha web app engineering & comic-studio design skill for apps/web (Next.js App Router, React 19, TypeScript strict, Tailwind CSS, OpenAPI-generated client, Clerk auth, and shared HTML5/CSS/SVG comic editor parity with Stage 10). Use whenever creating, editing, or reviewing code in apps/web or shared web packages.
license: Apache-2.0
metadata:
  author: comixlab
  version: "1.1.0"
---

# ComixLab Web Engineering & Comic-Studio Design Skill (`apps/web`)

Follow this skill alongside `AGENTS.md` and the companion skills in `.agents/skills/` whenever building or reviewing the ComixLab web application (`apps/web`).

## Companion Skill Workflow

Use the repo's 5-skill frontend stack in order — each skill has a distinct role:

1. **Visual Direction (`frontend-design` + Comic Studio Theme below)**: Design with unmistakable comic-book studio identity while keeping every screen clean, breathable, and distraction-free.
2. **React & Next.js Performance (`vercel-react-best-practices`)**: Zero lag, zero async waterfalls (`Promise.all`), RSC-first data loading, leaf-scoped Client Components, `next/dynamic` for heavy editor panels, no barrel imports, no redundant effects/re-renders.
3. **Component Architecture (`vercel-composition-patterns`)**: Compound components, explicit variants, lifted state, React 19 conventions, zero boolean prop proliferation.
4. **Pre-PR Audit (`web-design-guidelines`)**: Audit every screen against WCAG AA contrast (`>= 4.5:1` for normal text, `>= 3:1` for large text), keyboard focus rings, `aria-label` on icon-only buttons, `prefers-reduced-motion`, touch targets (`>= 44x44px`), form validation, and hydration safety.

## ComixLab Comic-Studio Visual Identity (Unmistakable, Clean, Zero-Clutter)

This palette and typography are the design brief: where `frontend-design` calls cream backgrounds or `#111` generic defaults, the brief below wins.

Opening ComixLab must immediately feel like opening a modern **comic creation studio** — crisp, bold, tactile, and ultra-clean:

- **Palette (Warm Print Paper + Crisp Ink + Disciplined Pop Accents):**
  - Canvas / page surface: warm comic paper `#FFFDF7` (outer studio desk `#F4EFE4`), high-contrast ink `#111111`, muted ink `#4A4A4A`.
  - Primary comic accents (used purposefully for CTAs, active panels, stage badges, and speech highlights): Ink Red `#E63946`, Panel Gold `#FFB703`, Studio Cyan `#0096C7`, Success Emerald `#16A34A`.
  - Never use generic dark-glass gradients, neon glow, or purple SaaS defaults.
- **Tactile Comic Craft (Restrained & Ultra-Clean):**
  - Crisp `2px solid #111111` ink borders and subtle hard-offset shadows (`3px 3px 0 #111111`) on cards, buttons, and panels — with generous whitespace so screens stay airy and scannable.
  - Subtle low-opacity halftone dot textures (`radial-gradient` CSS, zero raster bloat) reserved for empty states, hero framing, and comic desk backdrops.
  - Speech-bubble motifs for status callouts, onboarding hints, and stage progress indicators.
- **Typography (`next/font/google`, zero layout shift):**
  - Display / Studio Headings: `Comic Neue` bold (comic personality for titles/badges). Add any other display font to `docs/LICENSES.md` first.
  - Comic Dialogue & Bilingual Support: `Comic Neue` (Latin) + `Baloo 2` & `Noto Sans Devanagari` (Hindi/Devanagari conjunct & matra shaping + Hinglish).
  - UI Chrome & Captions: `Inter` (crisp legibility for forms, timelines, metadata, and tables).
- **Responsive Studio Layout (Mobile → Tablet → Desktop):**
  - Fluid responsive grids: single-column mobile upload/review flow (`< 640px`), collapsible inspector drawer on tablet (`640px–1024px`), and full 3-pane comic studio (page strip + live HTML/CSS/SVG canvas + bubble/panel inspector) on desktop (`>= 1024px`).
  - Zero horizontal overflow, `44x44px` minimum tap targets, smooth touch/pointer drag on canvas.

## Performance & Zero-Lag Engineering Rules

- **Zero Lag Interactions:** Use `useTransition` / `useDeferredValue` for inspector text edits, `useRef` for transient drag/pointer coordinates (commit to React state on pointer-up), and GPU-only CSS transforms (`transform`, `opacity` — never `transition: all`).
- **Multi-Page Virtualization / Containment:** Apply `content-visibility: auto` and `contain-intrinsic-size` on off-screen comic pages so 20+ page comics scroll at a locked 60fps.
- **Zero Client Waterfalls:** Prefetch/parallelize project, job, publication, and export fetches; stream slow sections with `<Suspense>` skeletons styled as blank comic panels.
- **Zero Web Client Issues:** Strict React Error Boundaries per route/editor pane, abortable `fetch` requests (`AbortController`), resilient retry/backoff on polling and R2 multipart uploads, and clean offline/409 conflict recovery banners.

## ComixLab Architectural Laws (Non-Negotiable)

1. **Contract-First API Client:** Generate TypeScript types from `packages/schemas/generated/openapi.v1.json` (`openapi-typescript`). Never hand-author API DTOs.
2. **Hexagonal Frontend Architecture:** Keep pure comic geometry, bubble hit-testing, undo/redo history, and revision state reducers in framework-free `*.ts` domain modules (unit-tested with Vitest). Isolate HTTP, Clerk auth, and R2 multipart upload I/O behind typed port interfaces and adapters.
3. **Stage 10 HTML5/CSS/SVG Canvas Parity:** Mirror `packages/adapters/publication_exporter/html_renderer.py` — normalized `0.0–1.0` rects, inline `<svg viewBox="0 0 100 100" preserveAspectRatio="none">` for vector bubble shapes/tails (bubble boxes are relative to their panel, not the page), HTML elements for editable text (never SVG `<text>`, which breaks Devanagari shaping), and strict escaping (zero `dangerouslySetInnerHTML`).
4. **Multi-Tenant Auth & Optimistic Locking:** Send the Clerk JWT only (it expires in about a minute, so fetch a fresh token per request). The API takes the workspace from the JWT; `X-Workspace-Id` is for `dev_header` auth in local/test only, is not in the CORS allow-list, and must never be sent from the browser app. Publication edits do not exist yet: the edit API (`PATCH /v1/publications/{id}` with `base_revision_id` from the `revision_id` in `GET .../publication`) is only planned in `docs/architecture/TECHNICAL_DESIGN.md`, and CORS has no `PATCH`. It must land in the API first; the client must not invent it. Handle `409 Conflict` explicitly once it does; validate `NEXT_PUBLIC_COMIXLAB_*` env vars once in a typed config module.
5. **Hard Repo Quality Gates:** Production TS/TSX files **<= 300 lines**, React components (`*.tsx`) **<= 80 lines**, hooks and other functions **<= 40 lines**, cyclomatic complexity **<= 10**, TypeScript `strict: true` (zero `any`), ESLint + `eslint-plugin-boundaries`, Prettier, Vitest + Testing Library (query by ARIA role/label), and zero-drift docs (`README.md`, `docs/STATUS.md`, `docs/TESTING.md`, ADRs).

## Backend Contract the Web App Builds On

`packages/schemas/generated/openapi.v1.json` is the source of truth; regenerate with `make codegen`. The `pnpm --filter @comixlab/schemas generate` script is still a placeholder `echo`, so the first web PR must wire `openapi-typescript` (and a CI drift check) before any client code. Every request carries the Clerk JWT only (no `X-Workspace-Id` from the browser; see Architectural Law 4).

| Flow | Endpoints | Notes |
| --- | --- | --- |
| Create + upload | `POST /v1/projects`, `POST /v1/projects/{id}/uploads/init`, `POST .../uploads/{upload_id}/complete`, `DELETE .../uploads/{upload_id}?object_key=...` | `init` returns presigned part URLs; PUT each part directly to R2 (not through the API, no `Authorization` header) and send each part's `ETag` to `complete`. `complete` is idempotent and returns the `job_id`; start the pipeline job with `POST /v1/projects/{id}/jobs` (send an `Idempotency-Key`) as the flow requires. |
| Job progress | `GET /v1/jobs/{job_id}` | Poll with backoff and `AbortController`. States: `queued`, `running`, `waiting_for_user`, `succeeded`, `failed`, `cancelled`. A full run takes minutes, not seconds (the PRD target is under 15 minutes for a 10-minute clip), so show stage progress. |
| Speaker review | `GET /v1/jobs/{job_id}/speakers`, `POST /v1/jobs/{job_id}/confirm-speakers` | The job pauses in `waiting_for_user` until confirmed; build this as a required step, not an optional one. |
| Pipeline artifacts | `GET /v1/jobs/{job_id}/story`, `/page-plan`, `/stylized-panels`, `/publication` | `publication` is the editable `PublicationDocument` v1.0 (normalized `0.0-1.0` rects); there is no edit endpoint yet (see Architectural Law 4). Panels return `image_key`/`image_bucket`, but no endpoint presigns panel images yet, so the canvas cannot show artwork until one is added. |
| Export | `GET /v1/jobs/{job_id}/export` (pipeline export), `POST /v1/publications/{job_id}/exports` (on demand, `202` + `export_id`), `GET /v1/jobs/{job_id}/exports/{export_id}` (`409` while pending), `GET .../exports/{export_id}/files/{fmt}` | The files route returns a short-lived presigned URL: open or navigate to it without the `Authorization` header (R2 CORS is not configured for the exports bucket, so a cross-origin `fetch()` will fail) and re-request it when it expires. A failed export stays `409`, so give the poll a timeout. |

Error handling the UI must cover: `404` for resources in another workspace, `401` (refresh the token and retry once), `409` for not-ready or revision conflicts, `413`/`422` for invalid uploads or bodies, `503` on enqueue failures (retryable), and stale presigned URLs. Known prerequisite: Cloudflare Access on `api-dev` blocks browser `OPTIONS` preflights until it is configured (`docs/STATUS.md`).
