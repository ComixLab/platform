# ADR 0002: PostgreSQL Persistence via SQLAlchemy 2.0, Alembic, and psycopg 3

- **Status:** Accepted
- **Date:** 2026-12-25

## Context
R1-alpha needs durable, tenant-scoped storage for projects, source assets, jobs, and stage runs behind the existing repository Ports, while keeping `packages/core` free of vendor SDKs (ADR 0001). The Dev stack uses PostgreSQL Flexible Server (Burstable B1ms).

## Decision
- Add `packages/adapters/postgres` implementing `ProjectRepositoryPort` and `JobRepositoryPort` with **SQLAlchemy 2.0** (typed ORM) and **psycopg 3** (`postgresql+psycopg`).
- Manage schema with **Alembic** migrations under `packages/adapters/postgres/migrations`. The database URL comes only from `COMIXLAB_DATABASE_URL`; `alembic.ini` holds no credentials and migrations fail fast when it is unset.
- Every query on user data filters by `workspace_id`; adapters map vendor exceptions to a vendor-neutral `PersistenceError`.
- The adapter is selected at composition time (`COMIXLAB_REPOSITORY_BACKEND=postgres`); the in-memory adapters remain the default for tests and local runs. The engine is created once in `build_container` at application startup.
- Stage runs are updated in place by position rather than deleted and re-inserted, to avoid write churn and primary-key sequence burn.

## Consequences
- Core and modules stay vendor-free; swapping the database means writing another adapter against the same Ports.
- Three new runtime dependencies (`sqlalchemy`, `alembic`, `psycopg[binary]`), all permissively licensed (MIT / MIT / LGPL-3.0 for psycopg; psycopg is used as an unmodified dynamically-linked library).
- Migrations are a deploy-time step and must be backward compatible for rolling releases.
