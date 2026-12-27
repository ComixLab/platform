# Testing

## Automated (runs on every PR)

| Layer | Where | What it covers |
| --- | --- | --- |
| Unit | `tests/unit/` | Worker retry/state semantics, API routes and hardening, OpenAPI spec and drift, Postgres repositories (SQLite), upload keys, FFmpeg env scrub, ASR timeout |
| Real media | `tests/unit/test_ffmpeg_normalize.py` | Real ffmpeg/ffprobe: portrait stays 1080x1920, 4K landscape becomes 1920x1080. Skips when the binaries are missing; CI installs them |
| Vertical slice | `tests/test_vertical_slice.py` | Upload to worker through in-memory adapters |
| Postgres | CI job `postgres-integration`, `tests/integration/` | Repositories against real Postgres |
| Static | CI: lint, `mypy --strict`, import-linter, schema-check | Style, types, hexagonal boundaries, generated-file drift |
| Security | CI: Gitleaks, Semgrep, dependency audit | Secrets, SAST, vulnerable deps |

Run locally: `uv run pytest`, then `make check`.

## Dev smoke test (manual, against the deployed stack)

`scripts/e2e_smoke.py` uploads `tests/fixtures/smoke_en.mp4` (an 8 s synthetic clip, self-generated so no third-party rights apply; regenerate with `scripts/make_smoke_clip.py`), then polls until the job reaches `succeeded`. It proves the whole chain, including KEDA starting the media and AI jobs with nobody triggering them.

```
E2E_API=https://api-dev.comixlab.dpdns.org E2E_PROJECT=prj_... \
E2E_TOKEN_CMD='<program + args printing a fresh Clerk JWT>' uv run scripts/e2e_smoke.py
```

Clerk tokens live about 60 s, so `E2E_TOKEN_CMD` is run before every API call (without a shell: a program and arguments, no pipes). The script PUTs to the presigned part URLs from `uploads/init`, so no storage credentials are needed. Last verified: 2026-12-27, all five stages (see below). The script ends non-zero unless Stage 5 ran and was confirmed.

### By hand through Swagger (no script)

1. In the Clerk dev instance, create a JWT template (Configure > JWT templates > Blank) named `dev-long` with a 3600 s lifetime and empty claims. Its tokens still carry `azp`, so the API's authorized-party check passes. Dev instance only.
2. On the Clerk-hosted account page console run `copy(await Clerk.session.getToken({template:'dev-long'}))`. The token is valid for an hour.
3. Sign in to Cloudflare Access, open `https://api-dev.comixlab.dpdns.org/docs`, click Authorize, paste the token.
4. `POST /v1/projects`, then `POST .../uploads/init`. Copy `parts[0].upload_url` and upload the clip: `curl -i -X PUT --data-binary @tests/fixtures/smoke_en.mp4 "<upload_url>"` (R2 CORS only allows the web origin, so the browser cannot PUT). Keep the `ETag` header.
5. `POST .../uploads/{upload_id}/complete` with the `object_key` and `{"part_number":1,"etag":"<ETag>"}`. Call it once: a repeat returns 500 (see `docs/STATUS.md`).
6. Poll `GET /v1/jobs/{job_id}` until `waiting_for_user`, read `GET /v1/jobs/{job_id}/speakers`, then `POST /v1/jobs/{job_id}/confirm-speakers`. The job ends `succeeded`.

Verified 2026-12-27: all five stages succeeded in dev, started unattended by KEDA (validate, normalize, transcribe, analyze, identify-speakers), and confirm ended the job `succeeded`.

## Evals (model quality, not CI)

See `evals/README.md`. ASR baselines are recorded there.

## Known gaps

The retry/backoff path has only been tested with fakes, not against real Azure queues, and 10/30-minute clips have not been run. Both are tracked in `docs/STATUS.md`.
