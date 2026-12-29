# ComixLab — Technical Design Document

**Version:** 2.0 · Baseline · 24 December 2026

## 1. Architectural Style

ComixLab is a **modular monolith with isolated, event-driven worker pools**, built on **Hexagonal Architecture (Ports & Adapters)**.

- **Domain and Modules (`packages/core`, `packages/modules`)** contain pure business rules and interfaces (ports). They NEVER import vendor SDKs, FastAPI, or SQLAlchemy directly.
- **Adapters (`packages/adapters`)** implement ports for specific vendors (Azure, Cloudflare R2, Clerk, Gemini, faster-whisper, OpenCV, Resend).
- **Module Isolation:** Modules communicate strictly via public module facades and domain events (transactional outbox)—never by querying another module's database tables.

```text
Browser (Next.js + Editor)
   ├── HTTPS (Cloudflare Access in Dev) ──> API (FastAPI, stateless)
   └── Direct Multipart Upload ───────────> Cloudflare R2 (S3 API)
                                                ▲
API ──> PostgreSQL (App Data + Job State + Outbox)
   └──> WorkflowPort (Dev: Azure Storage Queues | Prod: Temporal)
            ├──> worker-media  (FFmpeg, PySceneDetect, MediaPipe, OpenCV)
            ├──> worker-ai     (faster-whisper, WhisperX, pyannote, Gemini)
            └──> worker-render (Playwright + Shared HTML/CSS/SVG Renderer)
```

### Module Boundaries

| Module | Responsibility |
| --- | --- |
| `identity` | Users, workspaces, memberships, auth token verification |
| `projects` | Projects, rights attestations, source asset metadata, highlight inputs |
| `media` | Deep validation, normalization, shot/face analysis, frame extraction, OpenCV filters |
| `pipeline` | Job lifecycle, stage state machine, idempotency, retries, caching |
| `story` | Versioned `StoryDocument`, signal ranking, character registry |
| `compose` | Format-specific composers (`comic` first; `magazine` and `book` later) |
| `editor` | Publication layout, manual edit overlay, optimistic locking, prompt edit proposals |
| `publish` | Export jobs (PDF/PNG/ZIP), share links |
| `usage` | Per-stage cost, token, and compute metering; quotas |
| `trust` | Content moderation hooks, abuse/takedown workflows, audit log |

## 2. Processing Pipeline and Resumability

Stages execute as idempotent, checkpointed steps. Cache keys hash `(input_asset_hash, stage_settings, model_version, prompt_version)`.

1. `comixlab.media.validate` — Inspect headers, codecs, and duration via `ffprobe`; reject spoofed/corrupt files.
2. `comixlab.media.normalize` — Normalize VFR, rotation, and audio to a standard working copy.
3. `comixlab.ai.transcribe` — Transcribe and word-align (English, Hindi, Hinglish).
4. `comixlab.media.analyze` — Scene/shot boundaries, face bounding boxes, sharpness scores, OCR check.
5. `comixlab.ai.identify-speakers` — Diarize speakers and transition job to `waiting_for_user` for confirmation.
6. `comixlab.ai.build-story` — Combine ranked signals (user pins > highlights > engagement > AI) into `StoryDocument`.
7. `comixlab.ai.plan-pages` — Select panels, condense bubble dialogue, and plan layout.
8. `comixlab.media.stylize` — Apply OpenCV comic filters and smart crops.
9. `comixlab.render.compose` — Generate editable `Publication` draft.
10. `comixlab.render.export` — Render print/screen PDF, PNG, and ZIP on demand.

**Job States:** `queued` -> `running` -> `waiting_for_user` -> `succeeded` | `failed` | `cancelled`.

**Workflow Abstraction (`WorkflowPort`):**
- **Dev ($0):** PostgreSQL stores authoritative `Job` and `StageRun` state; Azure Storage Queues trigger Azure Container Apps Jobs. Crashed jobs resume cleanly from the last `succeeded` `StageRun`.
- **Prod (Scale):** Swap the adapter to Temporal Cloud (or self-hosted Temporal on dedicated compute) with zero changes to module business logic.

## 3. Core Data Contracts (`packages/schemas`)

All API contracts (OpenAPI 3.1) and domain documents (JSON Schema) live in `packages/schemas` and auto-generate Pydantic v2 and TypeScript types in CI.

### StoryDocument (Format-Neutral)

```json
{
  "schema_version": "1.0",
  "source": { "type": "video", "id": "src_01J...", "duration_ms": 600000 },
  "characters": [{ "id": "c1", "name": "Asha", "aliases": ["Ash"] }],
  "signals": { "must_include": [], "must_exclude": [] },
  "scenes": [
    {
      "id": "s1",
      "summary": "Asha reaches the station",
      "importance": 0.91,
      "reason": "High emotional peak + user highlight",
      "beats": [
        {
          "id": "b1",
          "start_ms": 12400,
          "end_ms": 15100,
          "speaker": "c1",
          "original_text": "We finally made it!",
          "language": "en",
          "confidence": 0.93,
          "candidate_frames": ["frame_0042", "frame_0045"]
        }
      ]
    }
  ]
}
```

AI-generated drafts and user `EditOperation` layers are stored separately so regeneration never silently overwrites manual edits.

## 4. API Design (Key Endpoints)

Every tenant-scoped table carries `workspace_id`.

**Request hardening (current behavior):**
- `X-Workspace-Id` must match `^[A-Za-z0-9_-]{1,64}$`; it is required outside `local`/`test` environments. Under `COMIXLAB_AUTH_PROVIDER=clerk` the header is ignored and the workspace is derived from the verified JWT (ADR-0003); it is trusted only with `dev_header` auth (`local`, `test` and `dev` without Clerk).
- `object_key` on upload complete/abort must live under `<workspace_id>/<project_id>/source/` (otherwise `400`); filenames are length-bounded and control characters / `.` / `..` rejected.
- `X-Request-Id` is echoed only if it matches `^[A-Za-z0-9._-]{8,64}$`; otherwise a server ID is generated.
- Secrets in `Settings` (`database_url`, R2 keys, Sentry DSN, OTLP headers) are `SecretStr`; storage/adapter errors are logged server-side, not returned to clients; `PersistenceError` maps to `503`.
- The Cloudflare Access middleware reuses one cached JWKS client per URL and verifies off the event loop.

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/projects` | Create project and record rights attestation |
| `POST /v1/projects/{id}/uploads/init` | Initialize R2 multipart upload; returns `upload_id` and presigned part URLs |
| `POST /v1/projects/{id}/uploads/{upload_id}/complete` | Verify ETag/size, finalize asset, enqueue validation |
| `DELETE /v1/projects/{id}/uploads/{upload_id}` | Abort multipart upload |
| `POST /v1/projects/{id}/jobs` | Start generation (`Idempotency-Key` required) |
| `GET /v1/jobs/{id}` | Fetch stage-by-stage job status and progress |
| `POST /v1/jobs/{id}/cancel` | Cancel running job and clean up partial working files |
| `POST /v1/jobs/{id}/confirm-speakers` | Submit user speaker-to-character mapping |
| `PATCH /v1/publications/{id}` | Apply user `EditOperation`s (requires `base_revision_id`; returns `409 Conflict` on stale write) |
| `POST /v1/publications/{id}/edit-proposals` | Request scoped AI prompt edit proposal |
| `POST /v1/edit-proposals/{id}/apply` | Apply accepted proposal (requires `base_revision_id`) |
| `POST /v1/publications/{id}/exports` | Request async PDF, PNG, or ZIP export (returns `export_id`) |
| `GET /v1/jobs/{id}/exports` | List a job's exports, newest first |
| `GET /v1/jobs/{id}/exports/{export_id}` | Export status (queued, running, succeeded, failed) and manifest (ADR-0020) |
| `GET /v1/jobs/{id}/exports/{export_id}/files/{fmt}` | Presigned download URL for one artifact |

## 5. Renderer Architecture (Editor and Export Parity)

- **Primary Engine:** Shared **React + HTML/CSS** renderer (`packages/renderer`) used identically in the browser editor and headless Playwright (`worker-render`).
- **Why HTML/CSS over pure SVG:** Native multi-line text wrapping, predictable CSS typography, and accurate **Hindi/Devanagari conjunct (matra)** shaping in Chromium PDF export. SVG is used strictly for vector speech-bubble shapes, tails, and action overlays.
- **Phase 1 Mandatory Spike:** Verify Devanagari, English, and Comic Neue / Baloo 2 font embedding in Playwright PDF output before building the full editor.

## 6. Tech Stack and Adapter Matrix

| Layer | Dev ($0 Target) | Prod / Scale Alternative |
| --- | --- | --- |
| **Web / Editor** | Next.js, React, TS, Tailwind CSS, shadcn/ui, TanStack Query, Zustand, `react-moveable` | Same |
| **API** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic | Horizontal scaling; extract hot modules if needed |
| **Database** | Azure DB for PostgreSQL Flexible Server (Burstable B1ms) | Higher tier + read replicas + partitioning |
| **Auth** | Clerk (Free tier) behind `AuthProviderPort` | Clerk Pro / Microsoft Entra / Auth0 / Keycloak |
| **Workflows / Queues** | Azure Storage Queues + Postgres state (`WorkflowPort`) | Temporal Cloud / self-hosted Temporal |
| **Cache** | In-memory / Postgres (`CachePort`) | Valkey / Managed Redis |
| **Object Storage** | Cloudflare R2 (S3 API) behind `StoragePort` | R2 Paid / Amazon S3 / Azure Blob |
| **Email** | Resend (Free tier) behind `EmailPort` | Resend Paid / Azure Communication Services |
| **Media & Vision** | FFmpeg (Debian build is GPL via libx264; PyAV wheels also bundle GPL x264/x265, see `docs/LICENSES.md`), PySceneDetect, MediaPipe, OpenCV, PaddleOCR | GPU FFmpeg, licensed style models |
| **Speech & LLM** | faster-whisper, WhisperX, pyannote.audio, Gemini API (test clips only) | Paid Gemini/Claude/OpenAI, AI4Bharat, GPU pools |
| **Observability** | OpenTelemetry -> Grafana Cloud Free + Sentry Free + Langfuse | Paid tiers / self-hosted |

## 7. Repository and Monorepo Layout

- **`ComixLab/.github` (Public):** Org-wide templates, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, reusable CI workflows.
- **`ComixLab/platform` (Public, Apache-2.0):** Application monorepo (`apps/`, `packages/`, `evals/`, `docs/`, `AGENTS.md`).
- **`ComixLab/infrastructure` (Private):** OpenTofu modules (`modules/`) and environments (`environments/dev/`, `environments/prod/`).

## 8. Quality, Licensing, and Evaluation

- **Tooling:** `uv` (Python), `pnpm` + Turborepo (TS), Ruff, `mypy --strict`, ESLint, Prettier, `import-linter`, `eslint-plugin-boundaries`, pytest + Testcontainers, Vitest, Playwright, k6.
- **Security CI:** Dependabot, Semgrep, Gitleaks, Grype, pinned GitHub Action commit SHAs.
- **License Ledger (`docs/LICENSES.md`):** Every model, font, and binary (especially FFmpeg LGPL vs. GPL builds and gated HuggingFace weights) must be recorded and approved before merging.
- **Eval Suite (`evals/`):** At least 30 rights-cleared clips (English, Hindi, Hinglish, vertical, noisy, silent) used to benchmark every prompt or model change.
