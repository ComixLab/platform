# ADR-0006: Worker retry semantics and queue port extension

## Status
Accepted

## Context
The drain loop marked a job FAILED on any exception, even when the queue would retry, checked the dequeue limit only after a failure, and used the full visibility lease as the retry delay (35 min).

## Decision
1. `QueueConsumerPort.set_retry_delay(stage, receipt, delay_seconds)` makes a failed message visible again after a short delay (Azure `update_message(visibility_timeout=...)`). Default 60 s via `COMIXLAB_WORKER_RETRY_DELAY_SECONDS`.
2. Jobs become FAILED only on `PermanentStageError` or on the final attempt (`dequeue_count >= max`). A message delivered more than `max` times (earlier containers were killed) fails the job without running the stage.
3. Messages are received one at a time so unstarted messages do not burn their visibility lease.
4. `FailureNotRecordedError`: if the FAILED state cannot be persisted, the message is not deleted.
5. A stale receipt on delete/update is logged, not fatal; the message is simply redelivered.
6. `ProjectRepositoryPort.get_latest_asset(workspace_id, project_id)` lets `start_job` enqueue a real source asset (409 if none).

## Consequences
Retries are faster and job state is truthful. Two port methods are added; adapters (Azure Queue, in-memory, Postgres) implement them.
