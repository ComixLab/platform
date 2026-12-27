# ADR-0011: Stage 6 Story Builder (`comixlab.ai.build-story`)

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** ComixLab Platform Engineering

## Context

Stages 1–5 produce three durable, versioned job artifacts in `cxl-story-documents-<env>`:
1. `transcript.v1.json` (Stage 3: word-timed transcript with detected language),
2. `analysis.v1.json` (Stage 4: shot boundaries, candidate frames, sharpness, and face boxes), and
3. `speakers.confirmed.<token>.v1.json` (Stage 5 + user confirmation: speaker clusters, turns, confirmed characters, and speaker-to-character mappings).

Stage 6 (`comixlab.ai.build-story`) must fuse these inputs into a format-neutral **StoryDocument v1.0** (`packages/schemas/story_document.v1.schema.json`) that downstream comic (R1), magazine (R2), and illustrated book (R3) composers share, while preserving `original_text` verbatim (including Hindi/Hinglish) and honoring user `must_include` / `must_exclude` editorial signals.

## Decision

1. **Hexagonal Port & Strategy Pattern (`StoryBuilderPort`):**
   - Define `StoryBuilderPort` in `packages/core/ports.py` and pure domain models (`StoryDocument`, `StoryScene`, `StoryBeat`, `StorySignals`, `StoryTimeRange`, `StorySource`, `story_document_to_dict`) in `packages/core/domain/story.py`.
   - Ship three deterministic, zero-cost CPU strategies in `packages/adapters/story_builder/` selectable via `COMIXLAB_STORY_BUILDER_BACKEND`:
     - `heuristic` (default): splits beats into scenes on pauses `>= COMIXLAB_STORY_SCENE_PAUSE_MS` (default `2500`) or Stage 4 shot cuts, selects up to `COMIXLAB_STORY_MAX_FRAMES_PER_BEAT` (default `3`) candidate frames per beat prioritizing faces then Laplacian sharpness, and scores scene importance (`must_include` -> `1.0`, multi-speaker dialogue + faces boosted).
     - `single_scene`: baseline strategy placing all non-excluded beats into a single scene for eval comparison.
     - `stub`: minimal deterministic strategy for unit tests and local CI.
   - **Eval-then-prune policy:** Keep `heuristic` and `single_scene` side by side until R1-Alpha story-quality evals compare them against an LLM-assisted story builder; prune the losing baseline afterward.

2. **Speaker Confirmation -> Stage 6 Handoff & Editorial Signals:**
   - `POST /v1/jobs/{job_id}/confirm-speakers` accepts an optional `signals` payload (`must_include` / `must_exclude` time ranges), validates upstream `transcript_key` and `analysis_key` before claiming, atomically transitions `IDENTIFY_SPEAKERS` to `SUCCEEDED` and the job to `RUNNING`, and enqueues `StageName.BUILD_STORY` (`comixlab-ai-build-story`) with idempotency key `<job_id>:build-story`.
   - Stage 6 rejects unconfirmed speaker documents with `PermanentStageError`.
   - When `must_include` and `must_exclude` overlap on a turn, `must_include` wins.

3. **Immutable Artifact Storage & Read API:**
   - Stage 6 writes an immutable artifact at `<workspace_id>/<project_id>/stories/<job_id>/story.<token>.v1.json` in `cxl-story-documents-<env>`, sets `stage_run.output_key`, and transitions the job to `SUCCEEDED` (`TERMINAL_STAGE = StageName.BUILD_STORY`).
   - Expose `GET /v1/jobs/{job_id}/story` returning `StoryDocumentResponse` (`404` for unknown/other-tenant job, `409` before Stage 6 finishes, `500` on corrupt artifact).

4. **Worker Pool Placement:**
   - Route `StageName.BUILD_STORY` to `COMIXLAB_WORKER_POOL=ai` (and `all`) so `worker-ai` drains `comixlab-ai-transcribe`, `comixlab-ai-identify-speakers`, and `comixlab-ai-build-story` without adding a new Container App Job or cost.

## Consequences

- **Zero extra runtime cost:** Runs on CPU inside existing `worker-ai` with zero external LLM API calls in R1-Alpha; swapping in an LLM-backed `StoryBuilderPort` adapter later requires zero changes to `packages/core`, worker handlers, or API routes.
- **Companion infra change required:** `ComixLab/infrastructure` must add `"comixlab-ai-build-story"` to `storage_queues` and `worker_ai`'s KEDA queue triggers.
- **EditProposal workflow:** Full interactive story-edit proposals (`EditProposal` / AI co-editor) remain tracked for the web editor milestone; Stage 6 already honors `must_include` / `must_exclude` signals through the StoryDocument v1.0 contract.
