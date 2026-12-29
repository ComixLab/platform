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

## 2. Engineering Craft: SOLID, DRY, Modularity & Clean Code (HLD → LLD)

1. **SOLID & Design Patterns:**
   - Every module, class, and function must have a single clear responsibility (SRP) and depend on abstractions/Ports rather than concrete vendors (DIP).
   - Prefer composition over inheritance, explicit dependency injection, and proven patterns (Repository, Strategy, Factory, Adapter, Outbox) where they reduce coupling—never over-engineer.
2. **DRY & Reusability:**
   - Never duplicate business rules, validation logic, error mapping, or UI primitives across apps or modules. Extract shared pure logic into `packages/core`, `packages/schemas`, or shared utilities.
3. **File & Function Length Limits:**
   - Functions are **<= 40 lines** and cyclomatic complexity **<= 10** (Ruff `C901`).
   - **TypeScript/React (`apps/web`, ESLint errors):** React component functions (`*.tsx`) are **<= 80 lines**; hooks, helpers and all other functions are **<= 40 lines** (blank lines and comments excluded); cyclomatic complexity **<= 10**; files **<= 300 lines**. Tests are exempt.
   - Production files are **<= 300 lines**. Both size limits are hard limits enforced by `scripts/check_code_size.py` in `make check` and CI (tests, generated code and Alembic revisions are exempt). Split by responsibility *before* a file or function crosses the limit; never pad, minify or move lines to dodge the check.
   - **No copy-paste, no magic values:** `scripts/check_duplicates.py` fails `make check` and CI on copied code blocks (extract a shared helper, e.g. `apps/worker/stages/common.py`), and Ruff `PLR2004`/`PLR0913` fail on unnamed numeric policy values and functions with more than 10 parameters. Name limits and defaults once (constant, typed Settings field or domain default) and reuse them.
   - **Open/closed:** adding a stage, endpoint, backend or detector should add a module or register a handler, not edit many existing files. Prefer dispatch tables/Strategy over if-chains on stage or type.
4. **Docstrings & Comments:**
   - Public modules, Ports, classes, and non-trivial functions must have concise docstrings stating contracts and invariants.
   - Inline comments explain *why* (non-obvious trade-offs, security invariants, edge cases), never restate *what* the code already says.

## 3. Naming and Coding Standards

- **Product prefix:** `comixlab` (or `cxl` for length-constrained infra names). Never use legacy `vtc`.
- **Environment variables:** `COMIXLAB_<MODULE>_<NAME>` loaded via typed Pydantic `BaseSettings`. Never read `os.environ` directly in business logic.
- **Logging:** Structured JSON logs via OpenTelemetry with `request_id`, `workspace_id`, and `job_id`. NEVER log secrets, tokens, or raw user transcripts.
- **Python:** Python 3.12+, `uv`, Ruff (strict lint + complexity), `mypy --strict`, pytest.
- **TypeScript:** Strict mode, `pnpm`, ESLint + `eslint-plugin-boundaries`, Prettier, Vitest.

## 4. Change Governance & Zero-Drift Documentation

- **Docs & README Sync (Mandatory):** Every PR that adds or changes architecture, folder structure, commands, config, APIs, schemas, or workflows MUST update all affected `README.md`, `AGENTS.md`, `docs/`, and examples in the same PR. Documentation must never drift out of sync with code.
- **Status Tracking:** A PR that completes, starts, or changes a tracked item MUST update `docs/STATUS.md` in the same PR and link or close the matching GitHub issue.
- **ADRs Required:** Before adding a new dependency, changing a port interface, or altering pipeline stages, create an ADR in `docs/adr/NNNN-title.md`.
- **License Check:** Before adding any AI model, font, or system binary, verify commercial compatibility and add an entry to `docs/LICENSES.md`.
- **Tests Required:** Every new module or adapter feature must include unit tests and adapter contract tests.
- **Pre-PR Verification:** Run `make check` (lint + complexity + size limits + typecheck + `import-linter` + unit tests + schema drift check) and ensure 100% pass before opening a PR.
- **Commits:** Conventional Commits (`feat(media): ...`, `fix(editor): ...`, `refactor(core): ...`, `adr: ...`, `chore(ci): ...`, `docs: ...`).

## 5. Repo Agent Skills (`.agents/skills/`)

Cross-agent `SKILL.md` playbooks live under `.agents/skills/` (following the open `agentskills.io` convention discovered natively by Gemini CLI and Codex; `.claude/skills` is a symlink to `.agents/skills` so Claude Code finds the same files). Before building or reviewing `apps/web`:

- `.agents/skills/comixlab-web/SKILL.md` — ComixLab web architecture (OpenAPI-generated client, HTML5/CSS/SVG comic editor parity with Stage 10, Devanagari typography, optimistic locking, tenant auth, and repo quality gates).
- `.agents/skills/frontend-design/SKILL.md` — Distinctive visual direction and typography (Anthropic, Apache-2.0).
- `.agents/skills/vercel-react-best-practices/SKILL.md` — 70 prioritized React & Next.js App Router performance rules (Vercel Engineering, MIT).
- `.agents/skills/vercel-composition-patterns/SKILL.md` — React 19 composition patterns and reusable component APIs (Vercel Engineering, MIT).
- `.agents/skills/web-design-guidelines/SKILL.md` — 100+ Web Interface Guidelines for pre-PR accessibility, UX, and hydration audits (Vercel Engineering, MIT).
