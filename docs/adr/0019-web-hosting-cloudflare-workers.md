# ADR-0019: Host apps/web on Cloudflare Workers (OpenNext) with a same-origin /api proxy

- **Status:** Accepted (size and first deploy must be verified, see Consequences)
- **Date:** 2026-12-29
- **Area:** `apps/web`, Cloudflare, `docs/adr/0018-web-app-stack.md`

## Context

`apps/web` has server-rendered dynamic routes (`/jobs/[jobId]`, `/studio/[jobId]`), so plain static hosting is not enough. `api-dev` sits behind Cloudflare Access: the API requires a `Cf-Access-Jwt-Assertion` header, which Access only adds after it validates a login cookie or a service token. Browser `fetch` calls send neither, so Access redirects them to its login page even with the `OPTIONS` preflight bypass in place. We already use Cloudflare for DNS, Access, R2 and the dev domain `comixlab.dpdns.org`.

## Decision

1. **Hosting:** Cloudflare Workers via `@opennextjs/cloudflare` (OpenNext) on the custom domain `app-dev.comixlab.dpdns.org`, config in `apps/web/wrangler.jsonc` and `open-next.config.ts`. Chosen over Vercel to keep the app on one platform and behind the existing Access app for `app-dev`, with no new vendor or GitHub app grant. Vercel remains the fallback if the Worker bundle does not fit the plan limit.
2. **Same-origin API proxy:** the browser calls `/api/v1/...`; the route handler `src/app/api/[...path]/route.ts` (logic in `src/server/api-proxy.ts`) forwards to the fixed `COMIXLAB_API_ORIGIN` and adds the Access service token headers `CF-Access-Client-Id` / `CF-Access-Client-Secret`. This replaces the CORS-with-credentials and cookie approaches: no cookie, no cross-origin call, no CORS dependency for API traffic (the API CORS settings stay for local development).
3. **Proxy rules (SSRF and leakage):** only `GET`, `POST`, `DELETE`; only paths under `/v1/` whose segments match `[A-Za-z0-9._~-]+` (no `.`/`..`, slashes, encoded traversal or absolute URLs); the URL is built from the fixed origin and re-checked; only `Authorization`, `Content-Type`, `Accept`, `Idempotency-Key` and `X-Request-Id` are forwarded; cookies are never forwarded in either direction; responses return only an allowlist of headers (`Content-Type`, `Content-Disposition`, `X-Request-Id`, `WWW-Authenticate`, `Retry-After`) and always carry `Cache-Control: private, no-store`; request bodies are capped at 1 MiB (uploads go direct to R2); redirects are never followed and an Access redirect or HTML 403 page becomes a 502; `workers_dev` and preview URLs are disabled so only the Access-protected custom domain serves the Worker; errors never echo secrets; nothing sensitive is logged.
4. **Uploads stay direct:** presigned multipart `PUT`s still go from the browser to R2, using the bucket CORS rule that already allows the `app-dev` origin and exposes `ETag`. Only API JSON goes through the proxy.
5. **Client config:** in production builds `NEXT_PUBLIC_COMIXLAB_API_URL` defaults to the same-origin path `/api`; local `next dev` keeps `http://localhost:8000`, and an absolute URL override still works. The CSP `connect-src` stays `'self'` plus R2 (the API origin is added only when an absolute URL is configured).
6. **Secrets:** `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` are Worker secrets (synced from GitHub secrets by the deploy workflow with `wrangler secret bulk`), never committed or exposed with `NEXT_PUBLIC_`. The service token `comixlab-web-dev` and its Service Auth policy on the `api-dev` Access app are managed in Cloudflare Zero Trust. It is valid for one year; rotate by creating a new token, updating the two Worker secrets, then deleting the old one.
7. **Deploy:** `.github/workflows/web-deploy.yml` runs `pnpm --filter @comixlab/web cf:deploy` on pushes to `main` that touch `apps/web`, using repo secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`; it skips with a notice when they are absent. Rollback: `wrangler rollback` to the previous Worker version, or redeploy the previous commit.

## Plan limits

Cloudflare's Workers limits page lists a 3 MB compressed Worker size on the Free plan (10 MB on Paid), 10 ms CPU per request, 100,000 requests per day and 50 subrequests per request on Free (https://developers.cloudflare.com/workers/platform/limits/).

## Consequences

- **Size measured on a GitHub runner** (`wrangler deploy --dry-run --outdir dist` after `opennextjs-cloudflare build`, OpenNext 1.21.2, Next 15.5.31): `Total Upload: 4814.66 KiB / gzip: 998.50 KiB`, about a third of the 3 MB Free limit. Re-measure when dependencies or routes grow; if it ever exceeds 3 MB: trim dependencies, move to the Paid plan ($5 per month) or fall back to Vercel.
- **Fonts are self-hosted.** `next/font/google` failed in 2 of 3 OpenNext builds on the runner (`TypeError ... next/font` while parsing the Google response), so the four families (Comic Neue, Baloo 2, Inter, Noto Sans Devanagari; all SIL OFL 1.1) are now subset woff2 files in `apps/web/src/fonts/` loaded with `next/font/local`, about 305 KB in total as static assets (they do not count towards the script size). They were built on a runner from `google/fonts` at a pinned commit with git blob SHA-1 verification; `web-ci` checks `SHA256SUMS`, and the source, versions and digests are in `docs/LICENSES.md`. The build retry loop is gone. `web-ci` also runs `cf:build` and `wrangler deploy --dry-run`, failing if the Worker exceeds 3 MB compressed.
- The Worker holds a credential that can reach `api-dev`; the proxy allowlist and the API's own Clerk JWT check are the controls. `api-dev` is not public: it sits behind its own Access app. The `app-dev` Access policy is the outer gate, and anyone who passes it can call allowed `/v1/*` routes through the proxy with their own bearer token, which the API still validates.
- Free-plan CPU limits could affect heavy server rendering; pages are thin and call the API, so this is expected to be fine.

## One-time setup (done by the owner, not by CI)

1. Cloudflare Zero Trust: service token `comixlab-web-dev` and a Service Auth policy on the `api-dev` Access app (done). The `app-dev` Access app already exists.
2. Worker secrets are synced by CI: the repo secrets `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` (the Access service token) are pushed into the Worker with `wrangler secret bulk` by the "Sync Worker secrets" step of `web-deploy.yml` after each deploy (values go through stdin, never argv or disk). Set them once with `gh secret set CF_ACCESS_CLIENT_ID < file`; rotate by updating the GitHub secrets and re-running the workflow. Delete any local copies afterwards.
3. GitHub repo secrets `CLOUDFLARE_API_TOKEN` (Workers Scripts:Edit, plus Workers Routes/Zone edit for the custom domain) and `CLOUDFLARE_ACCOUNT_ID`.
4. `NEXT_PUBLIC_COMIXLAB_DEV_TOKEN_UI=true` is set in the build step of `web-deploy.yml` (dev-only Worker) so the pasted-JWT box exists until Clerk sign-in lands; remove it when sign-in ships.
