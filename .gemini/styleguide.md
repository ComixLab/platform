# ComixLab Platform Review Style Guide

Every pull request in `ComixLab/platform` must uphold these engineering standards:

## 1. Hexagonal Architecture & SOLID / DRY
- **Strict layer boundaries:** `packages/core/` must remain framework-free (no FastAPI, SQLAlchemy, boto3, or Azure SDK imports). All external I/O belongs in `packages/adapters/` behind Protocol/ABC ports in `packages/core/ports.py`.
- **Thin delivery shells:** `apps/api/` and `apps/worker/` handle HTTP/queue wiring, auth middleware, and dependency injection only—never business logic. Keep routes modular under `apps/api/routers/`.
- **Single source of truth:** Contracts live in `packages/schemas/` (`openapi.v1.yaml`, `story_document.v1.schema.json`). Avoid duplicating models or constants.

## 2. Mandatory Test Pyramid & Static Quality
- **Tests required with every code change:** Ship unit tests (`tests/unit/`), integration tests (`tests/integration/` for DB/storage/queue adapters), and contract tests (`tests/contract/` for API/schema changes). Never merge untested production code.
- **Strict typing & lint:** Code must pass Ruff lint/format and `mypy --strict` with zero suppressed errors unless explicitly justified.

## 3. Security & Supply Chain
- **Zero hardcoded secrets:** Load configuration via `COMIXLAB_*` environment variables (backed by Azure Key Vault in dev/prod).
- **CI hygiene:** Pin all GitHub Actions to full 40-character commit SHAs on Node 24-native releases.

## 4. Zero-Drift Documentation
- Update `README.md`, `AGENTS.md`, or `docs/architecture/` in the same PR whenever public APIs, adapters, folder structure, or workflows change.
