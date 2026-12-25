# ADR-0003: Clerk JWT Authentication and Workspace Binding

- **Status:** Accepted
- **Date:** 2026-12-25

## Context

ComixLab needs production-grade, multi-tenant authentication and workspace isolation for its FastAPI control plane while keeping local development and unit testing ergonomic. Previously, caller identity relied solely on the `X-Workspace-Id` header, which is unsuitable for staging or production environments.

To follow the hexagonal architecture defined in ADR-0001, authentication verification must live behind a core port so the API and domain layers remain decoupled from any specific identity provider.

## Decision

1. **Introduce `AuthProviderPort` (`packages/core/ports.py`):**
   Define a minimal port returning an immutable `AuthPrincipal` value object (`user_id`, `workspace_id`, `email`, `org_role`) from a bearer token, raising `AuthenticationError` on invalid or missing credentials.

2. **Implement `ClerkAuthAdapter` (`packages/adapters/auth/clerk.py`):**
   - Verify Clerk-issued **RS256** JWT bearer tokens against the issuer's **JWKS** endpoint using `PyJWKClient` with key caching (`cache_keys=True`, `lifespan=300`, `timeout=5`).
   - Enforce HTTPS for `issuer` and `jwks_url`; when `jwks_url` is omitted, derive `<issuer>/.well-known/jwks.json`.
   - Require `exp`, `iat`, `sub`, and `iss` claims, and validate optional `audience` (`aud`) and `authorized_parties` (`azp`) restrictions.

3. **Workspace binding (Clerk v1/v2 `org_id` + personal workspace fallback):**
   - Extract organization claims from both Clerk v1 (`org_id`, `org_role`) and v2 (`o.id`, `o.rol`) token formats.
   - Validate organization workspace identifiers against the shared `WORKSPACE_ID_PATTERN` in `packages/core/domain.py`.
   - When no organization claim is present, reject the token if `require_org=True`; otherwise derive a deterministic personal workspace ID (`ws_<sub>`, or a SHA-256 fallback if `sub` exceeds the allowed pattern).

4. **Ignore `X-Workspace-Id` under Clerk auth:**
   In `get_current_principal` (`apps/api/dependencies.py`), when `auth_provider == "clerk"`, resolve the principal and `workspace_id` strictly from the verified JWT bearer token and ignore any client-supplied `X-Workspace-Id` header to prevent cross-tenant spoofing.

5. **Guard `dev_header` outside non-production environments:**
   `COMIXLAB_AUTH_PROVIDER=dev_header` is allowed only in `local`, `test`, and `dev` environments; `build_container` raises `ValueError` in all other environments (such as `staging` and `prod`).

## Consequences

- **Positive:** Strong cryptographic tenant isolation via verified RS256 signatures, protection against `X-Workspace-Id` spoofing, fast local/test workflows without external IdP calls, and clean provider swapability via `AuthProviderPort`.
- **Negative / Trade-offs:** Staging and production deployments must configure `COMIXLAB_AUTH_CLERK_ISSUER` (and optionally `COMIXLAB_AUTH_CLERK_JWKS_URL`, `COMIXLAB_AUTH_CLERK_AUDIENCE`, and `COMIXLAB_AUTH_CLERK_AUTHORIZED_PARTIES`) and require outbound HTTPS access to the JWKS endpoint (mitigated by 300s caching).
