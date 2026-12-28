# ComixLab Observability Guide ($0 Dev Stack)

ComixLab uses **OpenTelemetry (OTLP HTTP)** for distributed traces and metrics, **structlog / JSON logs** with `trace_id`/`span_id` correlation in Azure Log Analytics, and **Sentry** for exception grouping.

## Emitted Signals

### 1. Distributed Traces (OTLP `/v1/traces`)
- **API (`comixlab-api`):** Auto-instrumented via `FastAPIInstrumentor` (`apps/api/main.py`).
- **Workers (`comixlab-worker-media`, `comixlab-worker-ai`):** Every stage execution runs inside a `CONSUMER` span named `comixlab.stage.<stage>` with attributes:
  - `comixlab.stage`, `comixlab.workspace_id`, `comixlab.project_id`, `comixlab.job_id`, `comixlab.attempt`
- **Cross-queue propagation:** `StageHandoff` injects the active W3C `traceparent`/`tracestate` carrier into `_trace` on outgoing queue payloads so downstream worker stages link to upstream spans.
- **Short-lived job flush:** `apps/worker/main.py` calls `flush_observability()` in a `finally:` block so Container App Jobs flush spans, metrics, and Sentry events before exiting.

### 2. Metrics (OTLP `/v1/metrics`)
- `comixlab.stage.runs` (Counter): labels `stage`, `outcome` (`succeeded`, `waiting_for_user`, `failed`), `error_code`
- `comixlab.stage.duration_ms` (Histogram, `ms`): labels `stage`, `outcome`
- `comixlab.worker.drain.messages` (Counter): label `worker_pool`

### 3. Structured JSON Logs & Probes
- **API HTTP logs:** `RequestContextMiddleware` emits `http_request_completed` with `request_id`, `method`, `path`, `status_code`, `duration_ms`, plus `trace_id`/`span_id` when tracing is active.
- **Worker event logs:** `apps/worker/events.py` emits JSON lines with `workspace_id`, `project_id`, `job_id`, `stage`, `trace_id`, `span_id`, and `duration_ms` on failures.
- **Readiness probe:** `GET /readyz` executes `SELECT 1` against Postgres when configured and returns `503` if the database is unreachable.
- **Stage timestamps:** `stage_runs.started_at` and `stage_runs.completed_at` (Alembic migration `0002_stage_run_timestamps`) record per-stage execution windows in Postgres.

## Connecting Grafana Cloud Free + Sentry Free

1. Create free accounts on [Grafana Cloud](https://grafana.com/) and [Sentry](https://sentry.io/).
2. In Grafana Cloud (**Connections → OpenTelemetry (OTLP) → Configure**), generate an OTLP token and copy the base OTLP endpoint and `Authorization=Basic ...` header.
3. Store the three secrets in Azure Key Vault (`kv-cxl-dev`):
   - `obs-sentry-dsn` → `COMIXLAB_OBS_SENTRY_DSN`
   - `obs-otel-otlp-endpoint` → `COMIXLAB_OBS_OTEL_OTLP_ENDPOINT`
   - `obs-otel-otlp-headers` → `COMIXLAB_OBS_OTEL_OTLP_HEADERS`
4. Import `docs/observability/comixlab-overview-dashboard.json` in Grafana (**Dashboards → New → Import**).
