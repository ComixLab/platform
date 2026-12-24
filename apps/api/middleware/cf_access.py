"""Cloudflare Zero Trust Access JWT verification middleware for dev privacy."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from apps.api.config import Settings

PUBLIC_PATHS = frozenset({"/healthz", "/readyz"})


def _verify_cf_access_jwt(token: str, *, team_domain: str, audience: str) -> dict[str, object]:
    """Verify Cf-Access-Jwt-Assertion against Cloudflare Access JWKS."""
    import jwt  # type: ignore[import-not-found]
    from jwt import PyJWKClient  # type: ignore[import-not-found]

    scheme = "https"
    issuer = f"{scheme}://{team_domain.rstrip('/')}"
    jwks_url = f"{issuer}/cdn-cgi/access/certs"
    signing_key = PyJWKClient(jwks_url).get_signing_key_from_jwt(token)
    claims: dict[str, object] = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=audience,
        issuer=issuer,
    )
    return claims


class CloudflareAccessMiddleware(BaseHTTPMiddleware):
    """Rejects unauthenticated requests in dev before they reach route handlers."""

    def __init__(self, app: Callable[..., Awaitable[Response]], settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._settings = settings

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not self._settings.auth_cf_access_enabled or request.url.path in PUBLIC_PATHS:
            return await call_next(request)

        token = request.headers.get("Cf-Access-Jwt-Assertion")
        if not token:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing Cf-Access-Jwt-Assertion header"},
            )

        try:
            claims = _verify_cf_access_jwt(
                token,
                team_domain=self._settings.auth_cf_access_team_domain,
                audience=self._settings.auth_cf_access_audience,
            )
            request.state.cf_access_claims = claims
        except Exception:
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid Cloudflare Access JWT"},
            )

        return await call_next(request)
