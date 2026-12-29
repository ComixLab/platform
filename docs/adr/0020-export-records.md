# ADR-0020: Tracked, Deduplicated Export Records

- **Status:** Accepted
- **Date:** 2026-12-30
- **Stage:** Stage 10 (`comixlab.render.export`); amends ADR-0017

## Context

An export's state was inferred from whether its manifest object existed, so queued, running and failed exports all answered `409` (a failed one forever). Every re-export rendered and stored new files (about 68 MB) even for identical inputs, a reloaded page could not find earlier exports, and a failed pipeline Stage 10 stayed failed after a later export succeeded.

## Decision

1. **New port `ExportRepositoryPort`** (`packages/core/export_ports.py`; in-memory and Postgres adapters, migration `0003_exports`), separate from `JobRepositoryPort`. An `ExportRecord` holds status (`queued`, `running`, `succeeded`, `failed`), error code, fingerprint and manifest key. `succeeded` and `failed` are final, with the two exceptions in points 6 and 8 (`accepts_update`).
2. **Fingerprint** = renderer version + exporter backend + publication key + target + sorted formats, so the API can compute it at request time. The API learns the backend from its own `COMIXLAB_EXPORTER_BACKEND`, which must equal the render worker's (both shipped images set `playwright`; migration `0004_export_backend`). Publication keys are not content hashes, but each compose writes a new key that is never overwritten, so a key stands for its bytes. Bump `EXPORT_RENDERER_VERSION` when renderer output changes.
3. **Deduplication:** `claim` returns the job's non-failed export with the same fingerprint (partial unique index, so concurrent requests cannot both insert). `POST .../exports` enqueues only for a new record. Pipeline Stage 10 claims too: it reuses a finished export, and a request made while it renders joins it.
4. **API:** `GET /v1/jobs/{job_id}/exports/{export_id}` answers `200` with `status` and, once succeeded, `manifest` (breaking change to the previous manifest-or-`409` shape). `GET /v1/jobs/{job_id}/exports` lists the 20 newest.
5. **Healing:** when both the job and Stage 10 are `failed`, an export with the pipeline's target and formats (rendered on demand, or reused by `POST`) turns them into `succeeded`. A job still `running` is left to its pipeline retry, and a skipped delivery closes its record. An on-demand failure only marks its record.
6. **Lost messages:** an unsettled record untouched for 1 hour is failed with `ExportStale` when next read or requested, so it cannot block re-export. Age alone does not prove loss: a worker that still holds the message revives the record, and a finished render overrides the expiry, unless a newer live export has replaced it.
7. **Older exports:** a pipeline export without a record is still listed from the stage's manifest and readable by id. Older on-demand exports are not listed.

8. **Missing files:** before a finished export is reused, its manifest and files are checked (new `StoragePort.object_exists`). If any is gone the record is failed with `ExportMissing` and the export is rendered again.

9. **Lost state writes:** every record read or write on a failure path must succeed or the message is not acknowledged. Before a record is failed, the worker checks for its manifest and files; if they are intact the record is `succeeded` instead, because only the state write was lost.

## Consequences

- Deploy order: run migrations, merge, deploy the render worker image, then the API immediately (an old worker never updates records; the web deploys on merge and needs the new API).
- Known limit: a request made between compose and Stage 10 shares one record with the pipeline, so two render workers may render it at once. Both write the same keys, so a manifest checksum can disagree with the stored file. Fixing this needs per-render ownership on the record.
- A database error while recording on-demand progress leaves the queue message unacknowledged.
- The migration must run before the new API and render worker are deployed.
- Exported files and records are never cleaned up; retention is a follow-up.
