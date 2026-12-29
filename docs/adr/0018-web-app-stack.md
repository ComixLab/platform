# ADR-0018: Web App Stack (Next.js + React + Tailwind) and Dev-Token Auth Stopgap

- **Status:** Accepted
- **Date:** 2026-12-29
- **Area:** `apps/web`

## Context

R1-Alpha adds a browser UI (`apps/web`) for upload, pipeline progress, speaker confirmation, the bubble editor and exports. AGENTS.md section 4 requires an ADR before new dependencies; `docs/TECHNICAL_DESIGN.md` names part of this stack but not the exact choices or where we depart from it.

## Decision

1. **Stack:** Next.js 15 (App Router) + React 19, Tailwind CSS 4, `zod` for env validation, Vitest + Testing Library, ESLint (`next/core-web-vitals`) and `openapi-typescript` generating `packages/schemas/generated/ts/openapi.v1.ts` from the API OpenAPI document. A CI drift check mirrors the Python codegen check. Node 22 and pnpm 10.34 are pinned (`engines`, `packageManager`, `web-ci`), so the repo's `minimumReleaseAge`, `trustPolicy` and `blockExoticSubdeps` settings in `pnpm-workspace.yaml` are enforced.
2. **Hexagonal split in the client:** `domain/` is pure (geometry, editor reducer, pipeline, polling); `ports/` declares `ComixLabApiPort`, `UploadTransportPort` and `TokenProviderPort`; `adapters/` holds the fetch, R2 multipart and dev-token implementations. Components currently import the default adapter instances directly; injecting them through context is a follow-up.
3. **Departures from the technical design (intentional, for R1-Alpha):** no shadcn/ui (small in-house comic primitives), no TanStack Query (one abortable polling helper with backoff and timeout, `domain/polling.ts`) and no Zustand (a `useReducer` editor state with undo/redo). Revisit once server-state caching or cross-route state is needed.
4. **Auth stopgap:** the browser sends only `Authorization: Bearer <Clerk JWT>` (never `X-Workspace-Id`). Real Clerk sign-in is a **later PR**. Until then a dev-only box lets a developer paste a JWT. It is held **in memory only** (never `sessionStorage`), applied on submit rather than per keystroke, and requested through `TokenProviderPort.getToken()` **per request**, with one retry after a 401, because Clerk session JWTs live about a minute. The box is on outside production, and in production only with `NEXT_PUBLIC_COMIXLAB_DEV_TOKEN_UI=true` (set on the dev deployment only).
5. **Browser hardening:** `next.config.ts` sets CSP (`connect-src` limited to `self`, the configured API origin and R2), `frame-ancestors 'none'`, `nosniff`, a strict Referrer-Policy and a Permissions-Policy. Direct R2 multipart uploads require the bucket CORS rule to allow `PUT` from the web origin and expose `ETag`; the adapter fails loudly if it does not.
6. **Function-size policy for TypeScript:** `check_code_size.py` covers Python only, so `apps/web` enforces size in ESLint as **errors**: `max-lines-per-function` is 80 for React components (`**/*.tsx`, JSX is verbose) and 40 for hooks, helpers and other non-component functions (`**/*.ts`), both skipping blank lines and comments; `complexity` is 10 and `max-lines` is 300. Tests are exempt. The oversized components from the first cut were split into hooks and presentational parts in this PR.

## Consequences

- One more toolchain in CI (`web-ci`), documented in README and `docs/TESTING.md`.
- `eslint-plugin-boundaries` and Prettier from AGENTS.md section 3 are not configured yet; tracked in `docs/STATUS.md`.
- Hosting (Cloudflare Workers via OpenNext) and Clerk integration need their own ADR/PR; the CORS preflight bypass on Cloudflare Access is already in place, but cookie-less browser calls to an Access-protected `api-dev` still need a service-token or Access-bypass decision.
