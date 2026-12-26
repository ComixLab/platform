# ADR-0010: Enforced size limits and module layout

- **Status:** Accepted
- **Date:** 2026-12-27

## Context

AGENTS.md set targets of <= 300 lines per file and <= 40 lines per function, but only cyclomatic
complexity was enforced (Ruff `C901`). Reviewers (human and AI) read diffs, not totals, so files grew
past the targets one reasonable-looking change at a time: five files exceeded 300 lines (up to 618) and
21 functions exceeded 40 lines (up to 103). New features then required edits across many existing files
(a `StageRunner` that owned every stage, one `routers.py` for every resource, one `domain.py`).

## Decision

1. `scripts/check_code_size.py` is a hard gate in `make check` and the CI `lint` job: production files
   <= 300 lines and functions <= 40 lines. Tests, generated code and Alembic revisions are exempt.
   There is no baseline or allow-list: the limit is met by splitting by responsibility.
2. Review rules (`GEMINI.md`, `.gemini/styleguide.md`, `.coderabbit.yaml`) now require flagging size,
   SRP, open/closed and DRY violations instead of treating the numbers as approximate.
3. Layout that follows from splitting by responsibility (public import paths are unchanged):
   - `packages/core/domain/` is a package split by concern and re-exported from `packages.core.domain`.
   - `apps/api/routers/` has one module per resource; business rules live in `speaker_review.py` and
     `job_starter.py`, not in route functions.
   - `apps/worker/`: `runner` (job/stage state machine), `handlers` (one handler per stage, dispatch
     table), `handoff` (enqueue the next stage), `drain` (queue loop), `wiring` (composition root).
     Adding a stage means one handler, one handoff method and one stage module.
   - `packages/adapters/postgres/` is split into engine, mappers, projects and jobs repositories with a
     single `translate_db_errors` decorator; `opencv_analysis/` into detectors, sampling, stub, adapter.
   - Shared stage helpers (payload access, hashing, JSON artifact upload) live in `apps/worker/stages/common.py`.

## Consequences

- A change that crosses a limit fails CI locally and in review before it becomes a refactor.
- Behaviour is unchanged by this ADR: the exported OpenAPI spec is byte-identical and all tests pass.
- Duplicate-code detection is not automated; DRY remains a review rule.
