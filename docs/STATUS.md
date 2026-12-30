# ComixLab Status (R1-Alpha)

Single source of truth for what is built, verified, and left. Update it in the same PR that changes a row (see `AGENTS.md` section 4). Scope and phasing live in `docs/prd/PRD.md` section 5; decisions live in `docs/adr/`.

Last updated: 2026-12-30. How things are tested, with what is verified and what is still to test: `docs/TESTING.md` (verification matrix).

Legend: **Done** = merged and verified in dev. **Built** = merged, not verified end to end. **Open** = not started. Open work links to a GitHub issue.

## Pipeline stages

| Stage | Status | Evidence / notes |
| --- | --- | --- |
| 1 `comixlab.media.validate` | Done | ADR-0004; E2E in dev (2026-12-26) |
| 2 `comixlab.media.normalize` | Done | ADR-0004; portrait-safe scale, `veryfast`. 10/30-minute timing unverified (issue) |
| 3 `comixlab.ai.transcribe` | Done | ADR-0005; faster-whisper `small`. English WER 0.071, Hindi WER 0.524 (FLEURS, CPU) |
| 4 `comixlab.media.analyze` | Done | ADR-0008; OpenCV + pluggable `FaceDetectorStrategy` (`yunet` default, `haar`/`none` for eval); OCR deferred (`has_text_overlay=null`); E2E in dev (2026-12-27) |
| 5 `comixlab.ai.identify-speakers` | Done | ADR-0009; `SpeakerDiarizationPort` (`pause_heuristic` default, `single_speaker` baseline), `waiting_for_user`, `GET /v1/jobs/{id}/speakers`, `POST /v1/jobs/{id}/confirm-speakers`; E2E in dev through confirm (2026-12-27) |
| 6 `comixlab.ai.build-story` | Built | ADR-0011; `StoryBuilderPort` (`heuristic` default, `single_scene`/`stub`), `StoryDocumentV1` (`stories/<job_id>/story.<token>.v1.json`), `GET /v1/jobs/{id}/story`, hands off to Stage 7; dev E2E pending image deploy |
| 7 `comixlab.ai.plan-pages` | Built | ADR-0012; `PagePlannerPort` (`heuristic` default, `single_page`/`stub`), `PagePlanDocumentV1` (`page-plans/<job_id>/page_plan.<token>.v1.json`), `GET /v1/jobs/{id}/page-plan`, hands off to Stage 8; dev E2E pending deploy |
| 8 `comixlab.media.stylize` | Built | ADR-0014; `PanelStylizerPort` (`opencv` default with `comic_ink`/`halftone_pop`/`clean` presets, `stub`), `StylizedPanelsDocument` v1.0 (`stylized/<job_id>/stylized.<token>.v1.json` + panel JPEGs in `cxl-panel-assets-<env>`), `GET /v1/jobs/{id}/stylized-panels`; companion infra queue `comixlab-media-stylize` required for dev E2E |
| 9 `comixlab.render.compose` | Built | ADR-0016; `PublicationComposerPort` (`comic` default, `stub`), `PublicationDocument` v1.0, `worker-render` pool (`comixlab-render-compose`), `GET /v1/jobs/{job_id}/publication`, hands off to Stage 10; dev E2E pending deploy |
| 10 `comixlab.render.export` | Built | ADR-0017; `PublicationExporterPort` (`stub` default, `playwright` in `apps/worker/Dockerfile.render` with embedded fonts; infra `main` runs `playwright` on the dev render worker), shared HTML/CSS/SVG renderer, `ExportDocument` v1.0 (`cxl-exports-<env>`), `worker-render` pool (`comixlab-render-export`), `GET /v1/jobs/{job_id}/export`, on-demand `POST /v1/publications/{job_id}/exports` with `GET /v1/jobs/{job_id}/exports/{export_id}` and presigned `.../files/{fmt}` downloads; deterministic export errors are permanent; tracked and deduplicated export records (a render whose state write was lost is not recorded as failed) with status, `GET /v1/jobs/{job_id}/exports` list and Stage 10 healing (ADR-0020, needs migrations `0003_exports` and `0004_export_backend`); dev E2E pending deploy. File and record retention is not built |

## Platform capabilities

| Area | Status | Notes |
| --- | --- | --- |
| Multipart upload, tenant keys, per-upload token, size check | Done | |
| Job state, retry, cancel semantics | Done | ADR-0006 |
| Postgres repositories, Alembic | Done | Monotonic, row-locked `save()` |
| Clerk JWT auth, authorized parties, CORS | Done | ADR-0003; browser flow untested (no web app) |
| `request_id` from API to worker logs; `X-Request-Id` on unhandled 500s | Built | ADR-0021; `packages/adapters/observability/correlation.py`; not verified in dev |
| KEDA unattended start (media and AI queues) | Done | Verified 2026-12-26 |
| Code-quality gates: size limits, duplicate-block check, Ruff PLR2004/PLR0913 | Done | `scripts/check_code_size.py`, `scripts/check_duplicates.py`, `pyproject.toml`; AI reviewers told to check cross-file DRY and magic values |
| Checkpointed stage handoff (output key saved before publishing; replay reuses it) | Done | ADR-0013; `StageHandoff.resume`, `StageHandlers._checkpoint` |
| Queue backlog, wait-time, delivery-outcome and job-outcome metrics; Grafana dashboard and alert rules | Done | ADR-0015; `comixlab.queue.*`, `comixlab.job.outcomes`, `docs/observability/` |
| Grafana alert for on-demand export failures (`ComixLabExportFailed`) | Built (rule needs a manual import into Grafana; not verified in dev) | `comixlab.export.failures`, counted once per export; `docs/observability/` |
| OTLP logs export (API + workers), per-pool worker service names, API-to-worker trace propagation, producer/consumer spans for the service graph, Grafana logs/service-map/trace panels | Done (logs verified in Grafana from dev 2026-12-28) | ADR-0015 addendum; `packages/adapters/observability/otel_logs.py` |
| Logging hardening: single JSON schema + `service` field, one request log line (uvicorn access log off) with workspace/job ids, quiet polling/probes, failure levels and safe `error_location` | Done | `docs/observability/README.md`; `apps/api/middleware/request_log.py`, `packages/adapters/observability/json_log.py` |
| One log pipeline for API, workers and stdlib/uvicorn loggers; message-free tracebacks; redaction safety net | Done | `packages/adapters/observability/logging_setup.py`, `redaction.py` |
| Telemetry privacy: no request content or exception text in Sentry or spans, query strings redacted, OTel-only tracing with `trace_id` on Sentry events | Built | `docs/observability/README.md`; `packages/adapters/observability/sentry_setup.py`, `span_privacy.py`; covered by offline tests (`tests/unit/test_observability_privacy.py`), live Sentry and Grafana check in dev pending |
| ASR eval (`evals/asr`) | Built | English and Hindi (FLEURS). Hinglish loader open |
| API docs (Swagger `/docs`, exported OpenAPI spec) | Built | ADR-0007; PR #34 |
| Web app, editor, export | Built | R1-Alpha Next.js comic studio in `apps/web` (`/`, `/jobs/[jobId]`, `/studio/[jobId]`, offline `/studio/demo`), OpenAPI TS types in `packages/schemas/generated/ts/openapi.v1.ts`, and `web-ci` job (ADR-0018). Auth is a dev-only in-memory JWT box until Clerk sign-in lands; hosting (ADR-0019: Cloudflare Workers via OpenNext plus a same-origin `/api` proxy, PR open; lockfile committed and Worker size measured at 998.50 KiB gzip, first deploy pending), publication `PATCH` edit API, panel-image presign endpoint and `eslint-plugin-boundaries`/Prettier remain open; ESLint enforces component ≤80 / other functions ≤40 lines and complexity ≤10 as errors |

## Known gaps

Open items are intended to be mirrored as GitHub issues labelled `parked`. "Trigger" is when it must be done.

| Gap | Trigger |
| --- | --- |
| Outbox for stranded uploads and confirm-speakers (state saved, enqueue lost outside a worker) | Before alpha users |
| True stage lease (duplicate concurrent execution) | Before alpha users |
| Private container images (GHCR read token, registry blocks) | Before alpha users |
| User-assigned managed identity (no RBAC-before-job ordering) | Before alpha users |
| Postgres firewall and non-admin app login | Before real data |
| Reject `dev_header` auth in `dev` too (startup guard already forbids it outside local/test/dev) | Before alpha users |
| Cloudflare Access preflight (`OPTIONS`) bypass for `api-dev` | Before web app |
| 10/30-minute clip timing (normalize 900 s, ASR 2400 s limits); PRD IN2 requires 30 min for R1-Alpha | Before alpha users |
| Larger ASR model for Hindi (`small` WER 0.524) | Before Hindi launch |
| Hinglish eval loader (CS-FLEURS, non-commercial licence) | Before Hinglish launch |
| `import-linter` beyond `packages.core` | Before alpha users |
| Prune losing Stage 4 face detector (`yunet` vs `haar` strategy) after eval | After Stage 4 eval |
| Prune losing Stage 5 diarizer (`pause_heuristic` vs `single_speaker`) or upgrade to audio diarizer | R1-Beta / after alpha eval |
| Prune losing Stage 6 story builder (`heuristic` vs `single_scene`) or add LLM strategy after eval | R1-Beta / after alpha eval |
| Prune losing Stage 7 page planner (`heuristic` vs `single_page`) or add LLM strategy after eval | R1-Beta / after alpha eval |
| Evaluate Stage 8 stylizer presets (`comic_ink`, `halftone_pop`, `clean`) on real footage | After Stage 8 dev E2E |
| Worker-independent queue depth (Azure Monitor `QueueMessageCount` on `stcxlqueuesdev` in Grafana) | Covers the case where no worker can start; see ADR-0015 |
| Postgres cost verification (Students free-offer claim unverified) | Now (owner) |
