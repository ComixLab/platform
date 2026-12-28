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

## Addendum: OTLP logs and per-pool service names

- Logs are now also exported over OTLP (`/v1/logs`) next to traces and metrics: a structlog processor
  covers API events and a stdlib handler covers the workers' JSON lines. Records are emitted inside the
  active span, so Grafana correlates them by `trace_id`. OTel's own loggers are skipped to avoid a
  feedback loop when the exporter fails. Azure Log Analytics collection is unchanged.
- Each OTLP signal installs independently; one failing signal no longer disables the others.
- Worker `service.name` defaults to `comixlab-worker-<pool>`. Before this, the AI worker reported itself
  as `comixlab-worker-media`.
- The OpenTelemetry packages now require `>=1.46.0` (the stable logs API paths); `uv.lock` already
  resolved 1.46.2. No new dependency was added.
- The API now injects the trace carrier into queue messages it enqueues (`with_trace_context`), so a
  request and its worker stages share one trace.
- Each enqueue now runs inside a short PRODUCER span (`comixlab.queue.enqueue.<stage>`) and worker
  stage spans carry `messaging.system`/`messaging.destination.name`/`messaging.operation`. The worker's
  CONSUMER span is the producer's child, so one trace spans the API request and every stage. Verified in
  dev: the service graph shows each service connected to an `azure_storage_queue` node. A direct
  `api -> worker` edge is not drawn for slow handoffs because the generator pairs producer and consumer
  spans only within a short window and a queued message waits about a minute for KEDA to start the
  worker; the trace view is the authoritative call chain.
- Trace boundary: stages 1-5 share the job-start request's trace. After Stage 5 the job waits for speaker
  confirmation; the separate `confirm-speakers` request creates a new carrier for `BUILD_STORY`, so stages
  6-8 form a second trace. Correlate the two by `job_id`.
