# ADR-0007: Code-first OpenAPI with exported spec and Swagger UI

## Status
Accepted

## Context
`packages/schemas/openapi.v1.yaml` was a hand-written stub with no schemas that had already drifted from the FastAPI routes, which contradicts the contract-first rule if nobody keeps it current.

## Decision
1. The Pydantic DTOs and FastAPI routes are the source of truth for the HTTP contract.
2. `scripts/export_openapi.py` (run by `make codegen`) writes `packages/schemas/generated/openapi.v1.json`; `make check` already fails on drift under `packages/schemas/generated`, and a unit test asserts the committed file equals the live spec.
3. The hand-written yaml stub is removed.
4. Swagger UI (`/docs`), ReDoc (`/redoc`) and `/openapi.json` are served when `COMIXLAB_API_DOCS_ENABLED` is true; unset means on everywhere except `COMIXLAB_ENV=prod`.
5. Auth is advertised as an HTTP bearer scheme so Swagger's *Authorize* works with a Clerk JWT. Auth failures are still raised by our own handler (401 + `WWW-Authenticate`).
6. Operation ids equal the route function names, giving stable client method names.

## Consequences
Docs cannot drift silently. In dev the docs sit behind Cloudflare Access like the rest of the API. Clerk tokens expire in about 60 s, so Swagger sessions need a fresh token pasted in. A TypeScript client can be generated from the exported JSON later.
