# ADR-0015: Queue backlog, wait-time and job-outcome observability

## Status

Accepted

## Context

Stage spans, stage run/duration metrics and drain counts (OpenTelemetry, Grafana Cloud) show *what ran*,
not *what is waiting*. Stuck work (a queue that never empties, messages that exhaust their retries, a
job that fails) was only visible by reading logs. Workers are KEDA-scaled Container App Jobs that exit
when their queues are empty, so there is no long-lived process that can poll queue depth.

## Decision

1. **Port change:** `QueueConsumerPort.approximate_depth(stage) -> int` returns the approximate backlog;
   `QueuedStageMessage.enqueued_at` carries the queue insertion time. Azure Storage Queues supply both
   (`get_queue_properties().approximate_message_count`, `inserted_on`); the in-memory adapter mirrors them.
2. **Metrics** (OTLP, instruments created once in `packages/adapters/observability/instruments.py`):
   - `comixlab.queue.depth{queue}` gauge, set by each worker at the start and end of every drain.
   - `comixlab.queue.wait_ms{stage}` histogram, recorded on first delivery (`dequeue_count == 1`).
   - `comixlab.queue.events{stage,event}` counter: `retry_scheduled`, `permanent_failure`,
     `retries_exhausted`, `failure_not_recorded`.
   - `comixlab.job.outcomes{state,final_stage}` counter when a job reaches `succeeded` (terminal stage)
     or `failed`.
3. **Telemetry never breaks the pipeline:** a failing depth probe is logged and ignored.
4. **Dashboards and alerts are code:** `docs/observability/comixlab-overview-dashboard.json` and
   `comixlab-alert-rules.yaml` use name matchers that work with or without the `_total` /
   `_milliseconds` suffixes Grafana's OTLP gateway may add.
5. **`stage_runs.completed_at`** is cleared at the start of each attempt and persisted when a newer
   attempt clears it, so retried stages report the real end time.

## Consequences

- The depth gauge is only reported while a worker runs. KEDA starts workers when a queue has a backlog,
  so a growing backlog is normally visible. If no worker can start at all (identity, image or KEDA
  failure) the series goes stale; cover that blind spot with Azure Monitor `QueueMessageCount` on
  `stcxlqueuesdev` (zero code) and the "queue never empty" alert.
- Metric label sets stay bounded (queues, stages, a fixed set of events), so cardinality is low.
- Adding a stage adds a queue label value only; no dashboard change is needed.
