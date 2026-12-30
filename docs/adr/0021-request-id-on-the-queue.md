# ADR-0021: Carry the API Request Id on Queue Messages

- **Status:** Accepted
- **Date:** 2026-12-30
- **Stage:** all queued stages; extends ADR-0015

## Context

The API stamps every log line with a `request_id` and returns it as `X-Request-Id`, but the queue payload did not carry it, so worker logs for the work that request started could not be found by it.

## Decision

1. The queue payload gains an **optional** key `_request_id`, next to `_trace`. `with_trace_context` adds it at every enqueue site from the bound log context. `StageMessage`, `WorkflowPort` and the stage input fields do not change.
2. The worker drain binds a valid `_request_id` to the log context while it handles the message, so every line it logs carries `request_id` and follow-on messages inherit it.
3. The value is accepted only if it matches the pattern the API enforces on the header; anything else is ignored.

## Consequences

- Compatible both ways: messages already queued have no key and run as before; older workers ignore an unknown key. No deploy order is required.
- The id follows the message chain. Stages 1-5 carry the job-start request's id; `confirm-speakers` is a new request, so stages 6-10 carry its id. Use `job_id` to join the two.
- Traces are unchanged: the id is a log field only, not a span attribute or a metric label.
