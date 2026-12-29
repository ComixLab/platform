# Testing

## Automated (runs on every PR)

| Layer | Where | What it covers |
| --- | --- | --- |
| Unit | `tests/unit/` | Worker retry/state semantics, API routes and hardening, OpenAPI spec and drift, Postgres repositories (SQLite), upload keys, FFmpeg env scrub, ASR timeout |
| Real media | `tests/unit/test_ffmpeg_normalize.py` | Real ffmpeg/ffprobe: portrait stays 1080x1920, 4K landscape becomes 1920x1080. Skips when the binaries are missing; CI installs them |
| Vertical slice | `tests/test_vertical_slice.py` | Upload to worker through in-memory adapters |
| Postgres | CI job `postgres-integration`, `tests/integration/` | Repositories against real Postgres |
| Static | CI: lint, `mypy --strict`, import-linter, schema-check | Style, types, hexagonal boundaries, generated-file drift |
| Web (`apps/web`) | CI job `web-ci`, `apps/web/src/**/__tests__/` | OpenAPI TS drift check, TypeScript strict, ESLint (`max-lines <= 300`, `complexity <= 10`, `max-lines-per-function` as error: components (`*.tsx`) 80, hooks (`use-*`) and other functions 40), Vitest + Testing Library (adapters, export polling, env, inspector, `/api` proxy handler), `next build` |
| Security | CI: Gitleaks, Semgrep, dependency audit | Secrets, SAST, vulnerable deps |

Run locally: `uv run pytest`, then `make check`.

## Dev smoke test (manual, against the deployed stack)

`scripts/e2e_smoke.py` uploads `tests/fixtures/smoke_en.mp4` (an 8 s synthetic clip, self-generated so no third-party rights apply; regenerate with `scripts/make_smoke_clip.py`), then polls until the job reaches `succeeded`. It proves the whole chain, including KEDA starting the media and AI jobs with nobody triggering them.

```
E2E_API=https://api-dev.comixlab.dpdns.org E2E_PROJECT=prj_... \
E2E_TOKEN_CMD='<program + args printing a fresh Clerk JWT>' uv run scripts/e2e_smoke.py
```

Clerk tokens live about 60 s, so `E2E_TOKEN_CMD` is run before every API call (without a shell: a program and arguments, no pipes). The script PUTs to the presigned part URLs from `uploads/init`, so no storage credentials are needed. Last verified: 2026-12-27, Stages 1–5 (see below). The script ends non-zero unless Stages 5–8 succeed and `GET /story`, `GET /page-plan`, and `GET /stylized-panels` return 200.

### By hand through Swagger (no script)

1. In the Clerk dev instance, create a JWT template (Configure > JWT templates > Blank) named `dev-long` with a 3600 s lifetime and empty claims. Its tokens still carry `azp`, so the API's authorized-party check passes. Dev instance only.
2. On the Clerk-hosted account page console run `copy(await Clerk.session.getToken({template:'dev-long'}))`. The token is valid for an hour.
3. Sign in to Cloudflare Access, open `https://api-dev.comixlab.dpdns.org/docs`, click Authorize, paste the token.
4. `POST /v1/projects`, then `POST .../uploads/init`. Copy `parts[0].upload_url` and upload the clip: `curl -i -X PUT --data-binary @tests/fixtures/smoke_en.mp4 "<upload_url>"` (R2 CORS only allows the web origin, so the browser cannot PUT). Keep the `ETag` header.
5. `POST .../uploads/{upload_id}/complete` with the `object_key` and `{"part_number":1,"etag":"<ETag>"}`. A repeat returns the original job (idempotent).
6. Poll `GET /v1/jobs/{job_id}` until `waiting_for_user`, read `GET /v1/jobs/{job_id}/speakers`, then `POST /v1/jobs/{job_id}/confirm-speakers` (optionally with `signals`). That moves the job to `running`, Stage 6 builds `StoryDocumentV1` (`GET /v1/jobs/{job_id}/story`), Stage 7 plans comic pages (`GET /v1/jobs/{job_id}/page-plan`), Stage 8 stylizes panels (`GET /v1/jobs/{job_id}/stylized-panels`), and the job ends `succeeded`.

Verified 2026-12-27: all five stages succeeded in dev, started unattended by KEDA (validate, normalize, transcribe, analyze, identify-speakers), and confirm ended the job `succeeded`.

## Evals (model quality, not CI)

See `evals/README.md`. ASR baselines are recorded there.

## Verification matrix (as of 2026-12-27)

Update this table in the same PR that changes a row. "Dev" means the deployed stack, not CI.

| Area | Verified | Where | Still to test |
| --- | --- | --- | --- |
| Stages 1-3 (validate, normalize, transcribe) | Yes, dev, all succeeded unattended | Smoke clip, 2026-12-26 and 12-27 | 10- and 30-minute clips (normalize 900 s limit on 1 vCPU, ASR 2400 s replica timeout); PRD IN2 needs 30 min |
| Stage 4 (analyze) | Yes, dev, first run 2026-12-27 | Swagger E2E, job `job_c7582fb80ef24cbe` | Face detector choice (`yunet` vs `haar`) on real footage; longer clips |
| Stage 5 (identify-speakers) | Yes, dev, reached `waiting_for_user` with a speaker and sample frame | Same job | Multi-speaker audio (the smoke clip has one speaker); a real audio diarizer |
| Confirm speakers | Yes, dev, job ended `succeeded` | Same job | Repeating the confirm call (expect 409); wrong speaker or character mappings; corrupt artifact (expect 500 "Speakers artifact is corrupt") |
| Stage 6 (build-story + `GET /story`) | Unit tests (`tests/unit/test_build_story_stage.py`) | CI | Dev E2E after `api`/`worker-ai` redeploy; real Hinglish/multi-speaker clip |
| Stage 7 (plan-pages + `GET /page-plan`) | Unit tests (`tests/unit/test_plan_pages_stage.py`) | CI | Dev E2E after infra queue `comixlab-ai-plan-pages` is applied and `api`/`worker-ai` redeployed; real multi-scene clip |
| Stage 8 (stylize + `GET /stylized-panels`) | Unit tests (`tests/unit/test_stylize_adapter.py`, `tests/unit/test_stylize_stage.py`) | CI | Dev E2E after infra queue `comixlab-media-stylize` is applied and `api`/`worker-media` (Stage 8 consumer) and `worker-ai` (Stage 7 producer) are redeployed; visual check of `comic_ink`/`halftone_pop`/`clean` presets |
| Stage 9 (compose, `comixlab.render.compose` + `GET /v1/jobs/{job_id}/publication`) | Unit tests (`tests/unit/test_compose_adapter.py`, `tests/unit/test_compose_stage.py`): adapter script/geometry/schema tests, Stage 8 -> Stage 9 handoff, `render` worker pool routing, and `GET /v1/jobs/{job_id}/publication` | CI | Dev E2E after `render` worker deployment and Stage 8 -> Stage 9 handoff verification |
| Stage 10 (export, `comixlab.render.export` + `GET /v1/jobs/{job_id}/export` + on-demand exports and downloads) | Unit tests (`tests/unit/test_export_adapter.py`, `tests/unit/test_export_stage.py`, `tests/unit/test_export_on_demand.py`): HTML/CSS/SVG renderer, Stub & mocked Playwright adapters (plus `tests/unit/test_font_embed.py` and a real-Chromium PDF page-count test that runs only with the `playwright` package and a local Chrome/Chromium via `COMIXLAB_EXPORTER_CHROMIUM_PATH`), Stage 9 -> Stage 10 handoff, schema validation, and export endpoints | CI | Dev E2E with `worker-render` draining `comixlab-render-export` and real Playwright Chromium render verification |
| Upload init and complete | Yes, dev | Same job | Repeat `complete` (idempotent after PR #40; redeploy, then retest); multi-part uploads above 10 MB; abort upload |
| KEDA unattended start (media and AI queues) | Yes, dev | All E2E runs | Cold start after a long idle; two jobs at once |
| Retry, backoff, max-dequeue | Fakes only (`tests/unit`) | CI | Real Azure queues: force a stage failure, confirm backoff and `MaxDequeueExceeded` fail the job |
| Auth | Clerk JWT in dev (60 s and `dev-long` tokens) | Swagger E2E | Browser flow from the web app (not built); `azp` rejection with a wrong party; expired token |
| Tenant isolation | Unit and hardening tests | CI | Two real workspaces in dev: user A cannot read user B's job or objects |
| RBAC grants | Verified by role listing | 2026-12-26 | Optional CI check that the expected role assignments exist |
| Postgres | Integration tests in CI, row-locked saves | CI | Load; firewall and non-admin app login (gap) |
| Size and complexity gates | `make check` and CI `lint` | CI | Gate is required on platform `main`; infra has no branch protection on the free plan |
| Evals | English WER 0.071, Hindi WER 0.524 (FLEURS, CPU) | `evals/asr` | Hinglish loader, larger Hindi model |

## Known gaps

Anything in the "Still to test" column above. Open items are tracked in `docs/STATUS.md`.
