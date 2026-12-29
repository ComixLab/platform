# ADR-0020: Tracked, Deduplicated Export Records

- **Status:** Accepted
- **Date:** 2026-12-30
- **Stage:** Stage 10 (`comixlab.render.export`); amends ADR-0017

## Context

An export's state was inferred from whether its manifest object existed, so queued, running and failed exports all answered `409` (a failed one forever). Every re-export rendered and stored new files (about 68 MB) even for identical inputs, a reloaded page could not find earlier exports, and a failed pipeline Stage 10 stayed failed after a later export succeeded.

## Decision

1. **New port `ExportRepositoryPort`** (`packages/core/export_ports.py`; in-memory and Postgres adapters, migration `0003_exports`), separate from `JobRepositoryPort`. An `ExportRecord` holds status (`queued`, `running`, `succeeded`, `failed`), error code, fingerprint and manifest key. `succeeded` and `failed` are final.
2. **Fingerprint** = renderer version + publication key + target + sorted formats, so the API can compute it at request time. Publication keys are not content hashes, but each compose writes a new key that is never overwritten, so a key stands for its bytes. Bump `EXPORT_RENDERER_VERSION` when renderer output changes. The exporter backend is worker configuration and is not part of the fingerprint.
3. **Deduplication:** `claim` returns the job's non-failed export with the same fingerprint (partial unique index, so concurrent requests cannot both insert). `POST .../exports` enqueues only for a new record. Pipeline Stage 10 claims too: it reuses a finished export, and a request made while it renders joins it.
4. **API:** `GET /v1/jobs/{job_id}/exports/{export_id}` answers `200` with `status` and, once succeeded, `manifest` (breaking change to the previous manifest-or-`409` shape). `GET /v1/jobs/{job_id}/exports` lists the 20 newest.
5. **Healing:** a successful on-demand export turns a `failed` Stage 10 and its job into `succeeded`. An on-demand failure only marks its record.
6. **Lost messages:** an unsettled record untouched for 1 hour is failed with `ExportStale` when next read or requested, so it cannot block re-export.
7. **Older exports:** a pipeline export without a record is still listed from the stage's manifest and readable by id. Older on-demand exports are not listed.

## Consequences

- The migration must run before the new API and render worker are deployed.
- Exported files and records are never cleaned up; retention is a follow-up.
