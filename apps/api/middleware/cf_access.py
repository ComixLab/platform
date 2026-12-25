"""Cloudflare Zero Trust Access JWT verification middleware for dev privacy."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import lru_cache
from typing import TYPE_CHECKING

import structlog
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

if TYPE_CHECKING:
    from jwt import PyJWKClient

from apps.api.config import Settings

logger = structlog.get_logger("comixlab.cf_access")
PUBLIC_PATHS = frozenset({"/healthz", "/readyz"})


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    """Reuse one JWKS client per URL so signing keys are cached, not fetched per request."""
    from jwt import PyJWKClient

    return PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600, timeout=5)


def _verify_cf_access_jwt(token: str, *, team_domain: str, audience: str) -> dict[str, object]:
    """Verify Cf-Access-Jwt-Assertion against Cloudflare Access JWKS."""
    import jwt

    normalized_domain = (
        team_domain.strip()
        .removeprefix("https://")
        .removeprefix("http://")
        .rstrip("/")
    )
    issuer = f"https://{normalized_domain}"
    jwks_url = f"{issuer}/cdn-cgi/access/certs"
    signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token)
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

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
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
            claims = await run_in_threadpool(
                _verify_cf_access_jwt,
                token,
                team_domain=self._settings.auth_cf_access_team_domain,
                audience=self._settings.auth_cf_access_audience,
            )
            request.state.cf_access_claims = claims
        except Exception as exc:
            # Log the failure class only (expired vs JWKS fetch failure); never the token.
            logger.warning("cf_access_jwt_rejected", reason=type(exc).__name__)
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid Cloudflare Access JWT"},
            )

        return await call_next(request)
