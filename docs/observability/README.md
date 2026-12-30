# ComixLab Observability Guide ($0 Dev Stack)

ComixLab uses **OpenTelemetry (OTLP HTTP)** for distributed traces, metrics and logs, **structlog / JSON logs** with `trace_id`/`span_id` correlation (also kept in Azure Log Analytics), and **Sentry** for exception grouping only (no Sentry tracing or logs).

## Emitted Signals

### 1. Distributed Traces (OTLP `/v1/traces`)
- **API (`comixlab-api`):** Auto-instrumented via `FastAPIInstrumentor` (`apps/api/main.py`). FastAPI's built-in telemetry is switched off, since it exports exception messages, tracebacks and query strings.
- **Span privacy:** every span passes through `RedactingSpanExporter` (`span_privacy.py`) before export. `exception` events keep only the exception type, status descriptions are reduced to an exception type recorded on the same span (otherwise `[redacted]`), and URL query strings (`http.url`, `http.target`, `url.full`, `url.query`) are replaced with `[redacted]`.
- **Workers (`comixlab-worker-media`, `comixlab-worker-ai`):** Every stage execution runs inside a `CONSUMER` span named `comixlab.stage.<stage>` with attributes:
  - `comixlab.stage`, `comixlab.workspace_id`, `comixlab.project_id`, `comixlab.job_id`, `comixlab.attempt`
- **Cross-queue propagation:** every enqueue site (API job start, API confirm-speakers, `StageHandoff`) injects the active W3C `traceparent`/`tracestate` carrier into `_trace` on the queue payload via `with_trace_context`, so worker stages join the API request trace.
- **Short-lived job flush:** `apps/worker/main.py` calls `flush_observability()` in a `finally:` block so Container App Jobs flush spans, metrics, logs, and Sentry events before exiting.

### 2. Metrics (OTLP `/v1/metrics`)
| Metric | Type | Labels | Answers |
| --- | --- | --- | --- |
| `comixlab.stage.runs` | counter | `stage`, `outcome` (`succeeded`, `waiting_for_user`, `failed`), `error_code` | what ran and how it ended |
| `comixlab.stage.duration_ms` | histogram | `stage`, `outcome` | how long stages take |
| `comixlab.queue.depth` | gauge | `queue` | how much is waiting (backlog) |
| `comixlab.queue.wait_ms` | histogram | `stage` | how long a message waited before a worker started it |
| `comixlab.queue.events` | counter | `stage`, `event` (`retry_scheduled`, `permanent_failure`, `retries_exhausted`, `failure_not_recorded`) | delivery problems and retries |
| `comixlab.job.outcomes` | counter | `state` (`succeeded`, `failed`), `final_stage` | end-to-end job results |
| `comixlab.export.failures` | counter | `error_code` | on-demand exports that failed for good (pipeline Stage 10 failures are in `comixlab.stage.runs`) |
| `comixlab.worker.drain.messages` | counter | `worker_pool` | worker throughput |

Queue depth is reported by workers at the start and end of each drain (see ADR-0015). It is only
reported while a worker runs; add Azure Monitor `QueueMessageCount` on `stcxlqueuesdev` for a
worker-independent view.

### 3. Sentry errors
`configure_sentry` (`packages/adapters/observability/sentry_setup.py`) sends exception types and stack traces only:

- **No request content:** bodies, headers, cookies and query strings are not collected; database query data, AI prompts/outputs, frame variables and user info are off.
- **No free text:** exception messages are `[redacted]`; captured messages and breadcrumbs are dropped.
- **No log capture:** the logging integration is configured off, so log lines become neither Sentry events nor breadcrumbs. API errors come from the FastAPI integration and worker errors from `capture_stage_exception`.
- **No tracing:** OpenTelemetry is the only tracer (`traces_sample_rate=None`, which also ignores a caller's `sentry-trace` header). Each event is tagged `trace_id` with the OTel trace id; search that in Grafana.

### 4. Structured JSON Logs & Probes
- **One pipeline:** `configure_logging` (`packages/adapters/observability/logging_setup.py`) routes structlog events, stdlib loggers (workers' `emit_json`, adapters, libraries) and uvicorn's startup/error lines through the same processors to one JSON line each on stdout, which Azure Log Analytics collects. Every line has `event`, `level` (lowercase), `timestamp` (UTC ISO-8601), `service`, plus the correlation fields that apply (`request_id`, `workspace_id`, `project_id`, `job_id`, `stage`, `trace_id`, `span_id`); stdlib lines also carry `logger`.
- **Tracebacks:** `exc_info` becomes `error_type`, `stack` (`file:line in function`) and `caused_by` (types only), never messages, source or locals. Uncaught exceptions are logged the same way as `unhandled_exception`. Stdlib messages keep only their first line, and exception arguments are reduced to type names. Failures before `configure_logging` runs (for example an import error at boot) still print Python's plain traceback.
- **Redaction safety net** (`redaction.py`): values of keys containing authorization, cookie, token, secret, password or API key are masked (harmless names such as `token_count`, `tokenizer`, `total_token_usage` and `cookie_consent` stay readable), as are URL query strings (presigned URLs), bare `X-Amz-Signature`/`Credential`/`Security-Token` parameters, URL credentials, bearer/basic credentials and raw JWTs. It is a backstop, not permission: never log secrets, tokens, presigned URLs or raw user content.
- **Logs over OTLP (`/v1/logs`):** first-party lines are also exported (after redaction) to Grafana Cloud Loki with the active trace context, so Grafana links a log line to its trace. Third-party library logs are never exported. See `otel_logs.py`.
- **API HTTP logs:** `RequestContextMiddleware` emits exactly one `http_request_completed` per request (uvicorn's access log is disabled with `--no-access-log` in `apps/api/Dockerfile`) with `request_id`, `method`, `path`, `route`, `status_code`, `duration_ms`, `workspace_id` (from the authenticated principal), `project_id`/`job_id` (path params) and trace ids. Levels: 5xx `error`, other 4xx `warning`, successful `GET /healthz`, `/readyz`, `/v1/jobs/{job_id}` and `/v1/jobs/{job_id}/exports/{export_id}` `debug` (4xx stays a `warning`; a failed export answers `200` with `status: failed` and is reported by the worker logs), everything else `info`. Set `COMIXLAB_OBS_LOG_LEVEL=DEBUG` to see polling.
- **Worker event logs:** `apps/worker/events.py` emits JSON lines with `workspace_id`, `project_id`, `job_id`, `stage`, `trace_id`, `span_id`, and `duration_ms` on failures. `stage_failed` is `error` when the job is lost and `warning` while the queue will redeliver; it carries `error_code`, `error_location` (`file:line in function` of the raising frame, never the message) and, for deliberate `PermanentStageError`s only, a bounded `error_message`. Queue-level events (`queue_message_*`) describe the ack/retry decision and avoid repeating the error details.
- **Request id (ADR-0021):** the API's `request_id` travels on the queue payload as `_request_id`, so worker lines and follow-on stages carry it. Messages without it still run. Unhandled `500` responses also return `X-Request-Id`.
- **Readiness probe:** `GET /readyz` executes `SELECT 1` against Postgres when configured and returns `503` if the database is unreachable.
- **Stage timestamps:** `stage_runs.started_at` and `stage_runs.completed_at` (Alembic migration `0002_stage_run_timestamps`) record per-stage execution windows in Postgres.

## Connecting Grafana Cloud Free + Sentry Free

1. Create free accounts on [Grafana Cloud](https://grafana.com/) and [Sentry](https://sentry.io/).
2. In Grafana Cloud (**Connections → OpenTelemetry (OTLP) → Configure**), generate an OTLP token and copy the base OTLP endpoint and `Authorization=Basic ...` header.
3. Store the three secrets in Azure Key Vault (`kv-cxl-dev`); infra maps them into the API and both worker jobs:
   - `COMIXLAB-OBS-SENTRY-DSN` -> `COMIXLAB_OBS_SENTRY_DSN`
   - `COMIXLAB-OBS-OTEL-OTLP-ENDPOINT` -> `COMIXLAB_OBS_OTEL_OTLP_ENDPOINT`
   - `COMIXLAB-OBS-OTEL-OTLP-HEADERS` -> `COMIXLAB_OBS_OTEL_OTLP_HEADERS` (value `Authorization=Basic%20<base64 of instanceId:token>`; keep `%20`)
4. Import `docs/observability/comixlab-overview-dashboard.json` (**Dashboards -> New -> Import**).
5. Import `docs/observability/comixlab-alert-rules.yaml` (**Alerting -> Alert rules -> Import**) and attach a contact point (email/Slack). The import is manual: repeat it after changing the file.

The Grafana rules (`comixlab-alert-rules.yaml`) are the primary alerting; the Azure log alert (`alert-comixlab-job-failures-dev`, ComixLab/infrastructure) is only a backstop for when telemetry export to Grafana fails.

### Grafana contact point and notification policy (set up by hand)

Only the alert rules are in this repo. The email contact point and the notification policy were created in the Grafana UI, so set them up again if the Grafana stack is rebuilt:

1. **Alerting -> Contact points -> Add contact point:** name `comixlab-dev-email`, integration **Email**. Enter the recipient address in Grafana only; never commit it.
2. **Alerting -> Notification policies -> Default policy -> Edit:** contact point `comixlab-dev-email`, group by `grafana_folder` and `alertname`, repeat interval `4h`.
3. Use **Test** on the contact point to confirm that mail arrives.

## Grafana dashboard: service map, traces and logs

`comixlab-overview-dashboard.json` has three sections below the pipeline panels:

- **Service map (who calls whom):** a node graph built from traces (`traces_service_graph_*`), plus a table of the same edges (caller, callee, calls, failed). It shows `user -> comixlab-api`, and `comixlab-api`, `comixlab-worker-media` and `comixlab-worker-ai` each connected to an `azure_storage_queue` node (every enqueue runs inside a PRODUCER span `comixlab.queue.enqueue.<stage>` with `messaging.system`). A direct `api -> worker` edge does not appear for slow handoffs: Tempo pairs a producer and consumer span only if both arrive within its short pairing window, and a message waits about a minute for KEDA to start the worker. Fast handoffs inside one drain (media to media) do pair. For the full call chain open a trace. Stages 1-5 (validate through speaker detection) share one trace with the job-start API request. The job then waits for speaker confirmation; `confirm-speakers` is a separate API request that starts a new trace carrying stages 6-8 (the original trace is not restored), so correlate the two halves by `job_id`.
- **Recent traces:** a TraceQL table for the selected services. Open a trace to see the API request and every worker stage in one trace; Grafana jumps from a span to its logs (Tempo data source "trace to logs").
- **Logs:** log volume by level, a warnings-and-errors panel and the full log panel, with filters for **service**, **level**, **job id** and **free text**. `service_name` is the only Loki label; `detected_level`, `job_id`, `stage` and `trace_id` are structured metadata, so filter them after the selector (`{service_name=~"..."} | detected_level="error"`), never inside it.

Re-import the JSON (Dashboards > New > Import, same uid) after changing it.

## Adding a stage, queue, worker pool or container

| You add | Change in code/infra | Grafana change |
|---|---|---|
| A pipeline stage / queue | The `StageName` entry, its handler and pool mapping (needed anyway) | None. Queue depth, wait, stage metrics and alerts are label-driven (`by (queue)`, `by (stage)`). |
| A worker pool | `worker_pool` value and its job in infra | None. `service.name` defaults to `comixlab-worker-<pool>` (override with `COMIXLAB_OBS_SERVICE_NAME`). |
| A new container / service | Call `configure_logging`, `configure_sentry`, `configure_otel` at startup with a unique `service_name`, and map the three `COMIXLAB_OBS_*` secrets in infra (see the `observability_key_vault_secrets` local) | None for metrics, traces, logs and the service graph. Add a panel only for service-specific metrics. |
| A new custom metric | A `record_*` helper using `counter` / `histogram` / `gauge` (keep labels bounded) | Add a panel or alert rule for it. |

## Rollout order

Migrations are never applied automatically (no image or workflow runs Alembic).

**Export records (ADR-0020), in this order:**

1. `alembic upgrade head` (`0003_exports`, `0004_export_backend`; additive, old images are unaffected).
2. Merge (publishes new images; the web app deploys automatically).
3. Deploy the render worker image.
4. Deploy the API immediately after, and restart it. Its `COMIXLAB_EXPORTER_BACKEND` must equal the
   render worker's (both images set `playwright`).

**Stage timestamps rollout:**

1. **Run the Alembic migration first:** `COMIXLAB_DATABASE_URL=<dev url> uv run alembic upgrade head` applies
   `0002_stage_run_timestamps` (two nullable columns, safe on a live table). The new images select those
   columns, so deploy them only after the migration has run.
2. Deploy the API and worker images, then restart the API revision.
3. Run one job so the worker metrics exist, then import the dashboard and alert rules.

Worker counters come from short-lived processes, each with a unique `service.instance.id`, so the
dashboard and alert rules read them with `max_over_time` (summed across processes) rather than
`increase()`/`rate()`. Exception messages never reach spans or Sentry (only exception types); see
**Span privacy** and **Sentry errors** above.

## Debugging runbook

| Symptom | Look at | Likely cause |
| --- | --- | --- |
| A job is stuck in `running` | **Backlog by queue** and **Queue delivery outcomes**; Sentry; logs by `job_id` | worker not starting (KEDA, identity, image), or retries exhausted |
| Backlog never returns to 0 | `ComixLabQueueBacklogNotDraining`; worker job executions in Azure | workers failing on start or too slow |
| Messages wait long | **Queue wait p50/p95** | too few workers or a slow upstream stage |
| Stage failures | **Stage failures by error code**, then open the trace via the log `trace_id` | see the `error_code` |
| `ComixLabExportFailed` | Worker logs for the render export stage (`queue_message_permanent_failure`, `queue_message_max_retries_exceeded`); the export record's `error_code` | invalid export request, or the renderer kept failing. Exhausted retries also fire `ComixLabQueueRetriesExhausted` |
| API 5xx | **API 5xx ratio**, `GET /readyz`, Sentry | database unreachable, bad deploy |
| No data at all | Key Vault secrets, API/worker env (`COMIXLAB_OBS_*`), `flush_observability` logs | missing or wrong OTLP headers |
