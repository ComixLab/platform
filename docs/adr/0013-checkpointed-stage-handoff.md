# ADR-0013: Checkpoint a stage's output key before handing off to the next stage

- **Status:** Accepted
- **Date:** 2026-12-28
- **Deciders:** ComixLab Platform Engineering

## Context

Stages 3, 4 and 6 write a per-attempt artifact (`<name>.<token>.v1.json`), enqueue the next stage
with that key, and only then record `output_key` and `SUCCEEDED`. Enqueue-before-save is correct
(saving first could strand a job with no queued message), but a worker killed between the enqueue
and the save left no record of the key it published. The redelivered message then rebuilt the
artifact under a new token, so downstream stages and the job's own checkpoint could disagree
(for example a page plan built from story A while the Stage 6 checkpoint pointed at story B, or no
checkpoint at all when the final delivery was exhausted after the job had already succeeded).

## Decision

1. **Checkpoint first.** After the stage function returns, the handler saves `output_key` and
   `cache_key` on the `StageRun` (status stays `RUNNING`), then publishes the next stage, then marks
   `SUCCEEDED`. A `RUNNING`/`FAILED` stage with an `output_key` is the durable "pending delivery"
   record; no schema change is needed.
2. **Replay resumes.** `StageHandoff.resume` re-publishes the follow-on message from the recorded
   key (plus the one payload field carried from the replayed message) instead of running the stage
   again. Stages with deterministic output keys (validate, normalize) need no resume.
3. **Never reopen a finished job.** A replayed non-terminal stage no longer resets a `SUCCEEDED`
   job to `RUNNING`, and retry exhaustion for a stage with a recorded `output_key` after the job
   succeeded marks that stage `SUCCEEDED` instead of discarding it.

Downstream enqueue stays at-least-once; stage-level idempotency (`SUCCEEDED` stages are skipped)
absorbs the duplicate message.

## Consequences

- Positive: a successful job always retains the checkpoint of the artifact its downstream stages
  consumed; replays no longer redo expensive work (ASR, analysis) after a late crash.
- Negative: one extra job save per handing-off stage.
- Not solved: a message lost *outside* a worker (upload complete or confirm-speakers enqueue
  failing after the state change) still needs the outbox/sweeper tracked in `docs/STATUS.md`.
