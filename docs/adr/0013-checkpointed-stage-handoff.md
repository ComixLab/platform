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
3. **First recorded output wins.** Both repositories keep the first `output_key` (and its
   `cache_key`) ever recorded for a stage. A stale writer cannot erase it with a failure write, and
   a concurrent duplicate cannot replace it; `record_output` returns the persisted key and the
   handler publishes that one.
4. **Settle checkpointed stages.** A `RUNNING`/`FAILED` stage with an `output_key` whose follow-on
   stage already has a `StageRun` (or whose job already `SUCCEEDED`) had its handoff delivered: on
   redelivery or retry exhaustion only that stage is marked `SUCCEEDED`, the job state is left
   alone and nothing is re-published. On exhaustion with an undelivered handoff the checkpoint is
   re-published first. A replay never reopens a `SUCCEEDED` job.

Downstream enqueue stays at-least-once; stage-level idempotency (`SUCCEEDED` stages are skipped)
absorbs the duplicate message.

## Consequences

- Positive: a successful job always retains the checkpoint of the artifact its downstream stages
  consumed; replays no longer redo expensive work (ASR, analysis) after a late crash.
- Negative: one extra job save per handing-off stage.
- Known limits: (a) resume trusts the checkpoint even if the replayed message carries different
  inputs (for example confirm-speakers retried with a new speakers key after a crash); an input
  fingerprint stored with the checkpoint would close this. (b) Two truly concurrent deliveries can
  still both run the stage; only the stage lease tracked in `docs/STATUS.md` removes that. The
  recorded key stays consistent either way.
- Not solved: a message lost *outside* a worker (upload complete or confirm-speakers enqueue
  failing after the state change) still needs the outbox/sweeper tracked in `docs/STATUS.md`.
