# ComixLab Platform

**ComixLab** turns a video into an editable, publication-quality comic built on a format-neutral **Story Document** (supporting comics in R1, magazines in R2, and illustrated books in R3).

Licensed under the [Apache License 2.0](./LICENSE).

## Engineering Constitution & Standards
Every human contributor and AI coding agent **must** read [`AGENTS.md`](./AGENTS.md) before modifying code:
- **Hexagonal Architecture:** `packages/core` and `packages/modules/*` have zero vendor SDK imports (enforced by `import-linter`).
- **SOLID, DRY & Clean Code:** Focused modules (`<= 300` lines), concise functions (`<= 40` lines, Ruff McCabe `C901 <= 10`), enforced by `scripts/check_code_size.py`, `scripts/check_duplicates.py` (copy-paste blocks) and Ruff `PLR2004`/`PLR0913` (magic values, parameter count) in `make check` and CI, plus *why*-focused docstrings/comments.
- **Contract-First Schemas:** Edit `packages/schemas/*` first and run `make codegen` (CI blocks schema drift).
- **Zero-Drift Docs:** Every PR that changes architecture, commands, APIs, config, or folder structure must update all affected `README.md` and `docs/` files in the same PR.

## Repository Layout

```text
platform/
├── AGENTS.md                        # AI-agent & contributor engineering constitution
├── GEMINI.md                        # Gemini PR-review rules (derived from AGENTS.md)
├── .gemini/                         # Gemini Code Assist app: styleguide.md (mirror of GEMINI.md) + config.yaml
├── LICENSE                          # Apache-2.0
├── Makefile                         # infra-up, infra-down, codegen, check, test
├── docker-compose.yml               # Local Postgres 16, Azurite (queues), MinIO (R2/S3)
├── pyproject.toml                   # Python 3.12+, uv, Ruff (strict + C901), mypy --strict, import-linter
├── pnpm-workspace.yaml              # Hardened pnpm v10 workspace config
├── turbo.json                       # Turborepo v2 task graph
├── .github/
│   ├── copilot-instructions.md      # Points to AGENTS.md
│   └── workflows/
│       ├── ci.yml                   # lint, typecheck, arch-boundaries, schema-check, unit-tests, postgres-integration, security
│       ├── gemini-review.yml        # Comment-only trigger -> org reusable Gemini deep review (`@gemini-cli /review deep`)
│       ├── gemini-config-sync.yml   # Fails if .gemini/styleguide.md drifts from GEMINI.md
│       └── image-publish.yml        # linux/amd64 container image builds -> ghcr.io/comixlab/*
├── apps/
│   ├── api/                         # routers/ (one module per resource), DTOs, DI container, speaker_review/job_starter use-cases, CF Access guard, Dockerfile
│   ├── worker/                      # runner (state machine), handlers (per-stage), handoff (enqueue next), stages/, drain loop, wiring (composition root), main, Dockerfile
│   └── web/                         # R1-Alpha Next.js 15 / React 19 Comic Studio UI (/, /jobs/[jobId], /studio/[jobId], /studio/demo)
├── packages/
│   ├── core/                        # domain/ (entities by concern, re-exported flat) & typed Ports (zero vendor SDKs)
│   ├── modules/                     # Isolated domain modules
│   ├── adapters/                    # in_memory, r2 (boto3), azure_queue, auth/, media/, opencv_analysis/, faster_whisper/, speaker_diarization/, story_builder/, page_planner/, panel_stylizer/
│   └── schemas/                     # StoryDocument, Speakers, PagePlan, StylizedPanels JSON Schemas + OpenAPI 3.1 contract
├── scripts/
│   └── codegen_schemas.py           # Schema validator & codegen entrypoint
├── tests/
│   └── test_vertical_slice.py       # Unit tests for tenant keys, multipart upload & worker slice
└── docs/
    ├── prd/PRD.md
    ├── architecture/TECHNICAL_DESIGN.md
    ├── architecture/INFRASTRUCTURE.md
    ├── architecture/comixlab-architecture.excalidraw
    ├── adr/0001-hexagonal-modular-monolith.md
    ├── adr/0002-postgres-sqlalchemy-alembic-persistence.md
    └── LICENSES.md
```

## Quick Start (macOS Apple Silicon)

```bash
# Start local Postgres, Azurite (queues), and MinIO (R2/S3)
make infra-up

# Validate schemas and refresh generated markers
make codegen

# Run lint, complexity, file/function size limits, typecheck, architecture boundary checks, and schema drift check
make check

# Run Python and TypeScript test suites
make test

# Run PostgreSQL integration tests (target database name must end in _test; create it once)
docker compose exec postgres createdb -U comixlab comixlab_test
COMIXLAB_TEST_DATABASE_URL=postgresql+psycopg://comixlab:<local-dev-password>@localhost:5432/comixlab_test uv run pytest tests/integration/test_postgres_integration.py
```

## Authentication

The API enforces tenant-scoped authentication through `AuthProviderPort` (`packages/adapters/auth/`).

- `COMIXLAB_AUTH_PROVIDER=clerk`: Enable Clerk RS256 JWT verification via `ClerkAuthAdapter` (cached JWKS, Clerk v1/v2 `org_id` or deterministic personal `ws_` workspace binding). Client-supplied `X-Workspace-Id` headers are ignored when Clerk is active.
- `COMIXLAB_AUTH_CLERK_AUTHORIZED_PARTIES` (comma-separated web origins): when set, tokens whose `azp` is not listed are rejected. `COMIXLAB_API_CORS_ORIGINS` (comma-separated): browser origins allowed by CORS; empty disables CORS.
- `COMIXLAB_AUTH_CLERK_ISSUER`: HTTPS issuer URL for your Clerk instance (required when `COMIXLAB_AUTH_PROVIDER=clerk`).
- `dev_header` (`DevHeaderAuthAdapter`) is permitted only in `local`, `test`, and `dev` environments. See [ADR-0003](./docs/adr/0003-clerk-jwt-auth-and-workspace-binding.md).

Current build status and open work: [`docs/STATUS.md`](docs/STATUS.md). Testing: [`docs/TESTING.md`](docs/TESTING.md).

## Web App (`apps/web`)

Next.js 15 / React 19 comic studio (stack and decisions: [ADR-0018](./docs/adr/0018-web-app-stack.md)). Needs Node >= 22.12 and pnpm 10.34 (`corepack enable`).

```bash
pnpm install --frozen-lockfile
pnpm --filter @comixlab/web dev          # http://localhost:3000 (offline demo: /studio/demo)
pnpm --filter @comixlab/schemas generate # refresh TS types from packages/schemas/generated/openapi.v1.json
pnpm --filter @comixlab/schemas typecheck && pnpm --filter @comixlab/web typecheck
pnpm --filter @comixlab/web lint && pnpm --filter @comixlab/web test && pnpm --filter @comixlab/web build
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `NEXT_PUBLIC_COMIXLAB_API_URL` | `http://localhost:8000` (dev), `/api` (production build) | API base: an absolute URL or a same-origin path. An invalid value fails the build/boot loudly. Absolute URLs also feed the CSP `connect-src`. |
| `NEXT_PUBLIC_COMIXLAB_DEV_TOKEN_UI` | unset | Set `true` to show the paste-a-JWT box in a production build (dev deployment only). Always shown outside production. |

**Hosting** (ADR-0019): Cloudflare Workers via OpenNext on `app-dev.comixlab.dpdns.org` (`pnpm --filter @comixlab/web cf:build | cf:preview | cf:deploy`). The browser calls the same-origin `/api/v1/*` proxy, which adds the Cloudflare Access service token (Worker secrets `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET`; var `COMIXLAB_API_ORIGIN`), so no CORS or Access cookie is needed for API calls. Deploys run from `.github/workflows/web-deploy.yml` when repo secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` exist.

Auth is a **dev stopgap**: the pasted Clerk JWT lives in memory only and is requested per call (session JWTs last about a minute); Clerk sign-in is a later PR. The browser sends only `Authorization: Bearer`, never `X-Workspace-Id`. The web origin must be in `COMIXLAB_AUTH_CLERK_AUTHORIZED_PARTIES` (and `COMIXLAB_API_CORS_ORIGINS` for direct local calls), and the uploads bucket CORS must allow `PUT` and expose `ETag` (uploads go straight to R2, not through the proxy).

## API Docs (Swagger)

Interactive docs are served by the API itself: `/docs` (Swagger UI), `/redoc`, `/openapi.json`. Locally: `http://localhost:8000/docs`. In dev: `https://api-dev.comixlab.dpdns.org/docs` (behind Cloudflare Access).

- With `COMIXLAB_AUTH_PROVIDER=clerk` click **Authorize** and paste a Clerk session JWT (no `Bearer ` prefix). Tokens live about 60 s, so re-paste when you get a 401.
- With `dev_header` auth (local/test) leave Authorize empty; optionally set the `X-Workspace-Id` header.
- `COMIXLAB_API_DOCS_ENABLED` forces docs on/off; unset means on everywhere except `COMIXLAB_ENV=prod`.
- The committed spec is `packages/schemas/generated/openapi.v1.json` (exported from the app by `make codegen`; CI fails on drift). See ADR-0007.

## Worker Pools & Stages 1–10 Pipeline

The background worker (`apps/worker/`) supports all 10 pipeline stages — Stage 1 (validate) through Stage 10 (export) — routed by `COMIXLAB_WORKER_POOL`:

- `COMIXLAB_WORKER_POOL=media`: Runs Stages 1, 2, 4, and 8 (`VALIDATE`, `NORMALIZE`, `ANALYZE`, `STYLIZE`) using `apps/worker/Dockerfile` (FFmpeg + `media` dependency group with OpenCV and pinned YuNet ONNX).
- `COMIXLAB_WORKER_POOL=ai`: Runs Stages 3, 5, 6, and 7 (`TRANSCRIBE`, `IDENTIFY_SPEAKERS`, `BUILD_STORY`, `PLAN_PAGES`) using `apps/worker/Dockerfile.ai`, `packages/adapters/faster_whisper/` (`FasterWhisperAdapter`), `packages/adapters/speaker_diarization/`, `packages/adapters/story_builder/`, and `packages/adapters/page_planner/`.
- `COMIXLAB_WORKER_POOL=render`: Runs Stages 9 and 10 (`COMPOSE`, `EXPORT`) using `apps/worker/Dockerfile.render` (pinned Playwright + Chromium and embedded comic fonts, published as `ghcr.io/comixlab/comixlab-worker-render`) draining `comixlab-render-compose` and `comixlab-render-export`, marking the job `succeeded` after Stage 10 export and serving manifests via `GET /v1/jobs/{id}/publication`, `GET /v1/jobs/{id}/export`. Needs `Storage Queue Data Message Sender` on the render identity (Stage 9 enqueues Stage 10).
- `COMIXLAB_WORKER_POOL=all`: Runs all configured stages in a single worker process (useful for local development and tests).

Retry semantics: workers receive one queue message at a time. A transient failure leaves the job `running` and re-delivers the message after `COMIXLAB_WORKER_RETRY_DELAY_SECONDS` (default 60); the job becomes `failed` on a permanent error (unsupported or corrupt media) or when `COMIXLAB_WORKER_MAX_DEQUEUE_COUNT` is reached. Cancelled jobs are never revived.

The AI image bakes in the pinned ASR model (`COMIXLAB_ASR_MODEL=/opt/models/asr`, offline at runtime). `COMIXLAB_ASR_BACKEND` (`faster_whisper`|`stub`), `COMIXLAB_ASR_MODEL`, `COMIXLAB_ASR_MODEL_ID` (provenance label written to `model_name` in transcripts; defaults to the model path/name), `COMIXLAB_ASR_DEVICE`, `COMIXLAB_ASR_COMPUTE_TYPE`, `COMIXLAB_ASR_LANGUAGE` (empty = auto-detect) and `COMIXLAB_ASR_TIMEOUT_S` (enforced per decoded segment; must fit inside the queue visibility timeout) configure it.

Stage 3 consumes `audio_track_key`, writes `transcript.v1.json` (`packages/schemas/transcript_document.v1.json`) to `cxl-story-documents-<env>`, and enqueues Stage 4 (`comixlab.media.analyze`).

Stage 4 (`packages/adapters/opencv_analysis/`) analyzes `video_normalized.mp4` for shot boundaries, Laplacian sharpness, and face boxes using a swappable `FaceDetectorStrategy` (`COMIXLAB_FACE_DETECTOR=yunet|haar|none`, default `yunet` with pinned `/opt/models/yunet.onnx`). Candidate JPEGs are stored in `cxl-working-media-<env>` and durable `analysis.v1.json` (`packages/schemas/media_analysis.v1.json`) in `cxl-story-documents-<env>`, and enqueues Stage 5 (`comixlab.ai.identify-speakers`). Following our eval-then-prune policy (ADR-0008), losing candidate strategies are removed once benchmarked. Outside the media Docker image (where the ONNX model is baked at `/opt/models/yunet.onnx` in `apps/worker/Dockerfile`), `COMIXLAB_FACE_DETECTOR=yunet` (default) requires `COMIXLAB_FACE_MODEL_PATH`; alternatively, set `COMIXLAB_FACE_DETECTOR=haar` or `none` for local development without the ONNX file.

Stage 5 (`packages/adapters/speaker_diarization/`, ADR-0009) groups transcript segments behind the swappable `SpeakerDiarizationPort` (`COMIXLAB_DIARIZER_BACKEND=pause_heuristic|single_speaker|stub`, default `pause_heuristic`) and pauses the job in `waiting_for_user`. Review detected speakers via `GET /v1/jobs/{job_id}/speakers` and confirm character mappings via `POST /v1/jobs/{job_id}/confirm-speakers` (every detected speaker needs a mapping; `character_id: null` skips one; a video with no speakers confirms with `{}`) to resume the pipeline.

Stage 6 (`packages/adapters/story_builder/`, ADR-0011) fuses transcript, analysis, confirmed characters/mappings, and optional `must_include` / `must_exclude` signals behind the swappable `StoryBuilderPort` (`COMIXLAB_STORY_BUILDER_BACKEND=heuristic|single_scene|stub`, default `heuristic`). It writes an immutable `StoryDocumentV1` (`packages/schemas/story_document.v1.schema.json`) to `stories/<job_id>/story.<token>.v1.json` in `cxl-story-documents-<env>`, enqueues Stage 7 (`comixlab.ai.plan-pages`), and serves it via `GET /v1/jobs/{job_id}/story`.

Stage 7 (`packages/adapters/page_planner/`, ADR-0012) selects panels, condenses bubble dialogue (preserving `original_text` verbatim), computes face-preserving smart-crop boxes and face-avoiding bubble anchors, and plans comic page layouts behind the swappable `PagePlannerPort` (`COMIXLAB_PAGE_PLANNER_BACKEND=heuristic|single_page|stub`, default `heuristic`). It writes an immutable `PagePlanDocumentV1` (`packages/schemas/page_plan.v1.json`) to `page-plans/<job_id>/page_plan.<token>.v1.json` in `cxl-story-documents-<env>`, enqueues Stage 8 (`comixlab.media.stylize`), and serves it via `GET /v1/jobs/{job_id}/page-plan`.

Stage 8 (`packages/adapters/panel_stylizer/`, ADR-0014) smart-crops candidate frames from `cxl-working-media-<env>` and applies comic filters behind the swappable `PanelStylizerPort` (`COMIXLAB_STYLIZER_BACKEND=opencv|stub`, `COMIXLAB_STYLIZER_STYLE=comic_ink|halftone_pop|clean`, default `comic_ink`). It uploads stylized panel JPEGs to `cxl-panel-assets-<env>`, writes an immutable `StylizedPanelsDocument` v1.0 (`packages/schemas/stylized_panels.v1.json`) to `stylized/<job_id>/stylized.<token>.v1.json` in `cxl-story-documents-<env>`, hands off to Stage 9 (`comixlab.render.compose`), and serves it via `GET /v1/jobs/{job_id}/stylized-panels`.

Stage 9 (`packages/adapters/publication_composer/`, ADR-0016) fuses the Stage 7 page plan and Stage 8 stylized panels into an immutable `PublicationDocument` v1.0 (`packages/schemas/publication.v1.json`), hands off to Stage 10 (`comixlab.render.export`), and serves it via `GET /v1/jobs/{job_id}/publication`.

Stage 10 (`packages/adapters/publication_exporter/`, ADR-0017) renders `PublicationDocument` v1.0 via the shared HTML5/CSS/SVG comic renderer behind `PublicationExporterPort` (`COMIXLAB_EXPORTER_BACKEND=stub|playwright`, default `stub`; the render image sets `playwright`, other images keep `stub`, which writes placeholder bytes; fonts are embedded from `COMIXLAB_EXPORTER_FONT_DIRS`, see ADR-0017) into PDF, PNG, and ZIP artifacts in `cxl-exports-<env>`, writes an immutable `ExportDocument` v1.0 (`packages/schemas/export.v1.json`), marks the job `succeeded`, and serves `GET /v1/jobs/{job_id}/export`, on-demand `POST /v1/publications/{job_id}/exports` (returns the existing `export_id` for identical inputs; never fails the job, and heals a failed Stage 10 on success), `GET /v1/jobs/{job_id}/exports` (list), `GET /v1/jobs/{job_id}/exports/{export_id}` (status plus manifest; ADR-0020) and presigned `GET .../exports/{export_id}/files/{fmt}` downloads (API env `COMIXLAB_MEDIA_EXPORTS_BUCKET`, `COMIXLAB_EXPORT_DOWNLOAD_URL_TTL_S`, and `COMIXLAB_EXPORTER_BACKEND`, which must match the render worker).

## Repo Agent Skills (`.agents/skills/`)
Cross-agent `SKILL.md` playbooks for `apps/web` live in `.agents/skills/` (`comixlab-web`, `frontend-design`, `vercel-react-best-practices`, `vercel-composition-patterns`, and `web-design-guidelines`) following the open `agentskills.io` standard (see `AGENTS.md` §5 and `docs/LICENSES.md`).

## Automated Gemini Review
- **Automatic:** the [Gemini Code Assist](https://github.com/apps/gemini-code-assist) GitHub app reviews every non-draft PR. Rules: `.gemini/styleguide.md` (mirror of `GEMINI.md`; CI fails if they differ); behavior: `.gemini/config.yaml`. Free tier is limited to 33 PR reviews/day; comment `/gemini review` to re-run.
- **Deep (on demand):** comment `@gemini-cli /review deep` as a maintainer for a Pro-model review via the org reusable workflow. Text after the command is extra focus, e.g. `@gemini-cli /review deep focus on tenant isolation`.
- Review rules live in each repository's `GEMINI.md`; findings are advisory and must be verified against the code.

## Documentation
- **Product Requirements:** [`docs/prd/PRD.md`](./docs/prd/PRD.md)
- **Technical Design:** [`docs/architecture/TECHNICAL_DESIGN.md`](./docs/architecture/TECHNICAL_DESIGN.md)
- **Infrastructure & Operations ($0 Dev Stack):** [`docs/architecture/INFRASTRUCTURE.md`](./docs/architecture/INFRASTRUCTURE.md)
- **Architecture diagram (topology, hexagonal layers, pipeline, request flow, delivery):** [`docs/architecture/comixlab-architecture.excalidraw`](./docs/architecture/comixlab-architecture.excalidraw). Open it at <https://excalidraw.com> via menu > Open (or Cmd+O). Update it in the same PR as any change to stages, queues, ports, or topology.
- **ADRs:** [`0001`](./docs/adr/0001-hexagonal-modular-monolith.md), [`0002`](./docs/adr/0002-postgres-sqlalchemy-alembic-persistence.md), [`0013`](./docs/adr/0013-checkpointed-stage-handoff.md), [`0014`](./docs/adr/0014-panel-stylizer.md), [`0015`](./docs/adr/0015-queue-and-pipeline-observability.md), [`0016`](./docs/adr/0016-publication-composer.md), [`0017`](./docs/adr/0017-publication-exporter.md), [`0020`](./docs/adr/0020-export-records.md), [`0021`](./docs/adr/0021-request-id-on-the-queue.md)
- **Approved Models, Fonts & Binaries:** [`docs/LICENSES.md`](./docs/LICENSES.md)
