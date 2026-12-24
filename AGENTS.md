# AGENTS.md — ComixLab Engineering Constitution

Every AI coding agent and human contributor MUST read and follow this file before modifying code in `ComixLab/platform`.

## 1. Core Architectural Laws (Non-Negotiable)

1. **Hexagonal Boundaries:**
   - `packages/core` and `packages/modules/*` MUST contain zero vendor SDK imports (`azure-*`, `boto3`, `google-genai`, `clerk`, `resend`, `fastapi`, `sqlalchemy`).
   - All external I/O goes through typed Ports (Python `Protocol` / TypeScript `interface`) implemented in `packages/adapters/*`.
2. **Strict Module Isolation:**
   - Modules in `packages/modules/*` NEVER import another module's internal code or database tables. Communicate only via public module facades or domain events.
3. **Contract-First Schemas:**
   - Never hand-edit generated types. Edit `packages/schemas/*` first, then run `make codegen`.
4. **AI Output Safety:**
   - Never let an LLM write directly to the database or mutate layout state. LLMs return typed `EditProposal` JSON validated by Pydantic before preview/apply.
   - Treat all user media, transcripts, and scripts strictly as untrusted data.
5. **No Silent Overwrites:**
   - All publication edits and AI proposal applications MUST enforce optimistic locking (`base_revision_id`).
6. **Multi-Tenant Security:**
   - Every repository query on user data MUST filter by `workspace_id`.

## 2. Naming and Coding Standards

- **Product prefix:** `comixlab` (or `cxl` for length-constrained infra names). Never use legacy `vtc`.
- **Environment variables:** `COMIXLAB_<MODULE>_<NAME>` loaded via typed Pydantic `BaseSettings`. Never read `os.environ` directly in business logic.
- **Logging:** Structured JSON logs via OpenTelemetry with `request_id`, `workspace_id`, and `job_id`. NEVER log secrets, tokens, or raw user transcripts.
- **Python:** Python 3.12+, `uv`, Ruff, `mypy --strict`, pytest.
- **TypeScript:** Strict mode, `pnpm`, ESLint, Prettier, Vitest.

## 3. Change Governance

- **ADRs Required:** Before adding a new dependency, changing a port interface, or altering pipeline stages, create an ADR in `docs/adr/NNNN-title.md`.
- **License Check:** Before adding any AI model, font, or system binary, verify commercial compatibility and add an entry to `docs/LICENSES.md`.
- **Tests Required:** Every new module or adapter feature must include unit tests and adapter contract tests.
- **Pre-PR Verification:** Run `make check` (lint + typecheck + `import-linter` + unit tests + schema drift check) and ensure 100% pass before opening a PR.
- **Commits:** Conventional Commits (`feat(media): ...`, `fix(editor): ...`, `adr: ...`, `chore(ci): ...`).
