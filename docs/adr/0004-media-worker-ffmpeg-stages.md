
# ADR-0004: Media Worker Stages 1-2 (Validate and Normalize with FFmpeg)

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context:** R1-alpha Media Worker (`apps/worker`)

## Context

ComixLab's video-to-comic pipeline requires deterministic validation and normalization of user-uploaded source videos before downstream scene segmentation, frame selection, and transcription stages run. Source videos arrive with arbitrary containers, codecs, variable frame rates, resolutions, and may lack an audio stream entirely (for example, silent screen recordings, animations, or GIFs).

To preserve the repository's hexagonal architecture boundary, domain orchestration and stage runners must remain independent of vendor SDKs (Cloudflare R2, Azure Storage Queues) and external CLI tooling (`ffmpeg` / `ffprobe`). Additionally, the worker executes as Azure Container Apps Jobs triggered on queue depth, so it must drain available messages reliably, avoid stuck pipelines on transient crashes, and avoid infinite retries on permanent validation failures.

## Decision

We implement Media Worker Stages 1 (`VALIDATE`) and 2 (`NORMALIZE`) using the following architectural choices:

1. **Hexagonal Port Extensions (`MediaProcessorPort` and `QueueConsumerPort`):**
   - Introduce `MediaProcessorPort` in `packages/core` to abstract media probing (`probe`) and normalization (`normalize`) behind a strict contract returning a typed `MediaProbe` model.
   - Introduce `QueueConsumerPort` in `packages/core` to abstract message receipt (`QueuedStageMessage`, `QueueReceipt`), acknowledgment/deletion, and draining behavior independently of Azure Storage Queues.

2. **`FFmpegMediaAdapter` Subprocess Isolation:**
   - Implement `FFmpegMediaAdapter` in `packages/adapters/media/ffmpeg.py` by invoking system `ffmpeg` and `ffprobe` binaries strictly via `subprocess.run(..., shell=False)`.
   - No FFmpeg libraries are statically or dynamically linked into Python code, preserving clean CLI-boundary licensing (documented in `docs/LICENSES.md`).

3. **30-Minute Max Duration Guardrail (`1_800_000 ms`):**
   - Stage 1 (`VALIDATE`) probes the uploaded object and enforces a hard upper bound of 30 minutes (`1_800_000 ms`). Sources exceeding this limit or failing format/authorization checks raise `PermanentStageError` (non-retryable).

4. **Canonical Normalization Spec (1080p/30fps CFR + 16kHz Mono PCM WAV with `anullsrc` Fallback):**
   - Stage 2 (`NORMALIZE`) transcodes video to canonical 1080p / 30fps constant frame rate (CFR) and extracts audio to 16kHz mono PCM WAV for downstream speech transcription.
   - When the input probe reports no audio stream, `FFmpegMediaAdapter` synthesizes a silent audio track using FFmpeg's `anullsrc` filter so normalization succeeds cleanly rather than failing with a non-zero exit code.

5. **Enqueue-Before-Checkpoint Idempotency:**
   - In `_execute_stage`, the worker enqueues the next stage message (`NORMALIZE` after `VALIDATE`) *before* checkpointing the current job as `SUCCEEDED` in the database.
   - If the process crashes or the queue write fails before checkpointing, the retry safely re-runs and avoids leaving the pipeline permanently stuck in a `SUCCEEDED` state with no downstream message enqueued.

6. **Drain-and-Exit Container Apps Jobs Loop with Permanent Error Deletion:**
   - `apps/worker/main.py` (loop in `apps/worker/drain.py`, wiring in `apps/worker/wiring.py`) runs a bounded drain-and-exit loop suited for Azure Container Apps Jobs.
   - Permanent validation failures raising `PermanentStageError` are logged and immediately deleted from the queue rather than left to exhaust retry counts or poison-queue budgets, while transient/unexpected errors remain retriable.

## Consequences

- **Positive:**
  - Core stage orchestration (`StageRunner`) remains 100% unit-testable with fake `MediaProcessorPort`, storage, and queue adapters.
  - Silent videos are handled uniformly without special-casing downstream transcription.
  - Pipeline stalls from post-checkpoint crash windows are eliminated by enqueue-before-checkpoint ordering.
  - Container Apps Jobs compute scales down promptly once queued work is drained and permanent failures do not waste retry cycles.
- **Trade-offs / Risks:**
  - Enqueue-before-checkpoint means a crash between enqueue and DB save can occasionally produce a duplicate downstream message; downstream stages must remain idempotent.
  - Subprocess-based FFmpeg execution introduces local disk I/O overhead in the worker container, bounded by the 30-minute duration guardrail.
  - Worker container image builds must continue to include `ffmpeg` / `ffprobe` (Debian Bookworm CLI packages) and pass licensing checks in `docs/LICENSES.md`.
