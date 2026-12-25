# ComixLab Platform

**ComixLab** turns a video into an editable, publication-quality comic built on a format-neutral **Story Document** (supporting comics in R1, magazines in R2, and illustrated books in R3).

Licensed under the [Apache License 2.0](./LICENSE).

## Engineering Constitution & Standards
Every human contributor and AI coding agent **must** read [`AGENTS.md`](./AGENTS.md) before modifying code:
- **Hexagonal Architecture:** `packages/core` and `packages/modules/*` have zero vendor SDK imports (enforced by `import-linter`).
- **SOLID, DRY & Clean Code:** Focused modules (`<= 300` lines), concise functions (`<= 40` lines, Ruff McCabe `C901 <= 10`), and *why*-focused docstrings/comments.
- **Contract-First Schemas:** Edit `packages/schemas/*` first and run `make codegen` (CI blocks schema drift).
- **Zero-Drift Docs:** Every PR that changes architecture, commands, APIs, config, or folder structure must update all affected `README.md` and `docs/` files in the same PR.

## Repository Layout

```text
platform/
├── AGENTS.md                        # AI-agent & contributor engineering constitution
├── GEMINI.md                        # Gemini PR-review rules (derived from AGENTS.md)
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
│       ├── gemini-review.yml        # Thin trigger -> org reusable Gemini PR review (on PR open, new commits, or `@gemini-cli /review`)
│       └── image-publish.yml        # linux/amd64 container image builds -> ghcr.io/comixlab/*
├── apps/
│   ├── api/                         # Thin FastAPI controllers, DTOs, DI container, CF Access guard, Dockerfile
│   └── worker/                      # Idempotent StageRunner, validate/normalize stages, CLI entrypoint, Dockerfile
├── packages/
│   ├── core/                        # Pure domain entities & typed Ports (zero vendor SDKs)
│   ├── modules/                     # Isolated domain modules
│   ├── adapters/                    # in_memory, r2 (boto3), azure_queue adapters
│   └── schemas/                     # StoryDocument v1.0 JSON Schema + OpenAPI 3.1 contract
├── scripts/
│   └── codegen_schemas.py           # Schema validator & codegen entrypoint
├── tests/
│   └── test_vertical_slice.py       # Unit tests for tenant keys, multipart upload & worker slice
└── docs/
    ├── prd/PRD.md
    ├── architecture/TECHNICAL_DESIGN.md
    ├── architecture/INFRASTRUCTURE.md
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

# Run lint, complexity, typecheck, architecture boundary checks, and schema drift check
make check

# Run Python and TypeScript test suites
make test

# Run PostgreSQL integration tests (target database name must end in _test)
COMIXLAB_TEST_DATABASE_URL=postgresql+psycopg://comixlab:comixlab_dev_password@localhost:5432/comixlab_test uv run pytest tests/integration/test_postgres_integration.py
```

## Automated Gemini Review
- Runs automatically when a PR is opened, marked ready, or updated (docs/lockfile-only and very large PRs are skipped).
- `@gemini-cli /review` — fast review (forces a run even on skipped PRs). Comment on the PR as a maintainer.
- `@gemini-cli /review deep` — stronger, costlier Pro-model review for risky changes.
- Text after the command is passed as extra focus, e.g. `@gemini-cli /review deep focus on tenant isolation`.
- Review rules live in each repository's `GEMINI.md`; findings are advisory and must be verified against the code.

## Documentation
- **Product Requirements:** [`docs/prd/PRD.md`](./docs/prd/PRD.md)
- **Technical Design:** [`docs/architecture/TECHNICAL_DESIGN.md`](./docs/architecture/TECHNICAL_DESIGN.md)
- **Infrastructure & Operations ($0 Dev Stack):** [`docs/architecture/INFRASTRUCTURE.md`](./docs/architecture/INFRASTRUCTURE.md)
- **ADRs:** [`0001`](./docs/adr/0001-hexagonal-modular-monolith.md), [`0002`](./docs/adr/0002-postgres-sqlalchemy-alembic-persistence.md)
- **Approved Models, Fonts & Binaries:** [`docs/LICENSES.md`](./docs/LICENSES.md)
