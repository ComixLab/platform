# ADR 0001: Hexagonal Modular Monolith with Event-Driven Worker Pools

- **Status:** Accepted
- **Date:** 2026-12-24

## Context
ComixLab needs commercial-grade architectural isolation (swappable cloud, storage, queue, auth, and AI vendors) while operating on a $0 development stack during Months 1–6.

## Decision
Build `ComixLab/platform` as a **Hexagonal Modular Monolith** with isolated event-driven worker pools (`media`, `ai`, `render`):
- `packages/core` and `packages/modules/*` contain pure domain rules and typed Ports (`Protocol` / `interface`) with zero vendor SDK imports, enforced in CI by `import-linter`.
- `packages/adapters/*` holds all vendor integrations (PostgreSQL, Azure Storage Queues, Cloudflare R2, Clerk, Gemini, faster-whisper, OpenCV, Resend).
- `WorkflowPort` uses Azure Storage Queues + PostgreSQL state in Dev and swaps to Temporal in Prod without modifying business logic.

## Consequences
- Zero vendor lock-in for core domain logic and fast local testing with in-memory adapters.
- Slightly more upfront interface boilerplate, offset by strict CI boundary enforcement.
