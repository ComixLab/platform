"""OpenAPI metadata shared by the app factory and the spec exporter."""

from __future__ import annotations

from typing import Any

API_TITLE = "ComixLab Platform API"
API_VERSION = "0.1.0"

API_DESCRIPTION = """\
Turn a video into a comic. Control-plane API for projects, direct-to-storage \
multipart uploads, and pipeline jobs.

**Authentication.** `Authorization: Bearer <Clerk session JWT>`. In Swagger UI click \
*Authorize* and paste the token (no `Bearer ` prefix). Clerk tokens live about 60 seconds. \
Every call is scoped to the workspace in the token; the `X-Workspace-Id` header is only \
honoured in `local`/`test` with dev-header auth.

**Upload flow.** `POST /v1/projects` -> `POST .../uploads/init` (returns presigned part URLs) \
-> `PUT` each part straight to storage (keep each `ETag`) -> `POST .../uploads/{id}/complete` \
(returns a `job_id`) -> poll `GET /v1/jobs/{job_id}`.

**Idempotency.** `POST /v1/projects/{id}/jobs` requires an `Idempotency-Key` header; \
repeating a key returns the original job.
"""

TAGS_METADATA: list[dict[str, Any]] = [
    {"name": "health", "description": "Liveness and readiness probes (no auth)."},
    {"name": "projects", "description": "Projects, rights attestation, and multipart uploads."},
    {"name": "jobs", "description": "Pipeline jobs and per-stage checkpoints."},
]

# Documented once, referenced by every authenticated route.
COMMON_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Missing, invalid, or expired bearer token."},
    422: {"description": "Request validation failed."},
    503: {"description": "Persistence backend unavailable; retry."},
}
