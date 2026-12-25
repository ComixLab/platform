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

Clerk tokens live about 60 s, so `E2E_TOKEN_CMD` is run before every API call (without a shell: a program and arguments, no pipes). The script PUTs to the presigned part URLs from `uploads/init`, so no storage credentials are needed. Last verified: 2026-12-26 (all three stages succeeded on attempt 1, both jobs started unattended).

## Evals (model quality, not CI)

See `evals/README.md`. ASR baselines are recorded there.

## Known gaps

The retry/backoff path has only been tested with fakes, not against real Azure queues, and 10/30-minute clips have not been run. Both are tracked in `docs/STATUS.md`.
