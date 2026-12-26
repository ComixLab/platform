"""Clerk JWT authentication adapter."""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from typing import Any, Protocol
from urllib.parse import urlparse

import jwt
from jwt import PyJWKClient, PyJWKClientError, PyJWTError

from packages.core.domain import WORKSPACE_ID_PATTERN, AuthPrincipal
from packages.core.errors import AuthenticationError
from packages.core.ports import AuthProviderPort

_REQUIRED_CLAIMS = ["exp", "iat", "sub", "iss"]


class _SigningKey(Protocol):
    key: Any


class JWKClientProtocol(Protocol):
    """Minimal JWKS client interface for dependency injection and testing."""

    def get_signing_key_from_jwt(self, token: str) -> _SigningKey: ...


def _require_https_url(value: str, label: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"{label} must be an HTTPS URL")
    return value.rstrip("/") if label == "issuer" else value


def _derive_personal_workspace(subject: str) -> str:
    candidate = f"ws_{subject}"
    if WORKSPACE_ID_PATTERN.fullmatch(candidate):
        return candidate
    digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()[:32]
    return f"ws_{digest}"


def _extract_org_claims(claims: dict[str, Any]) -> tuple[str | None, str | None]:
    org_id_raw = claims.get("org_id")
    org_role_raw = claims.get("org_role")
    org_id = org_id_raw if isinstance(org_id_raw, str) and org_id_raw else None
    org_role = org_role_raw if isinstance(org_role_raw, str) and org_role_raw else None

    v2_org = claims.get("o")
    if isinstance(v2_org, dict):
        v2_id = v2_org.get("id")
        v2_role = v2_org.get("rol")
        if org_id is None and isinstance(v2_id, str) and v2_id:
            org_id = v2_id
        if org_role is None and isinstance(v2_role, str) and v2_role:
            org_role = v2_role

    return org_id, org_role


class ClerkAuthAdapter(AuthProviderPort):
    """Verifies Clerk-issued RS256 JWT bearer tokens via JWKS."""

    def __init__(
        self,
        *,
        issuer: str,
        jwks_url: str | None = None,
        audience: str | None = None,
        authorized_parties: Collection[str] | None = None,
        require_org: bool = False,
        jwks_client: JWKClientProtocol | None = None,
    ) -> None:
        self._issuer = _require_https_url(issuer, "issuer")
        resolved_jwks_url = jwks_url or f"{self._issuer}/.well-known/jwks.json"
        self._jwks_url = _require_https_url(resolved_jwks_url, "jwks_url")
        self._audience = audience or None
        self._authorized_parties = frozenset(p for p in (authorized_parties or ()) if p)
        self._require_org = require_org
        self._jwks_client: JWKClientProtocol = (
            jwks_client
            if jwks_client is not None
            else PyJWKClient(
                self._jwks_url,
                cache_keys=True,
                lifespan=300,
                timeout=5,
            )
        )

    def _extract_org_and_workspace(
        self,
        claims: dict[str, Any],
        sub: str,
    ) -> tuple[str, str | None]:
        org_id, org_role = _extract_org_claims(claims)
        if org_id is not None:
            if not WORKSPACE_ID_PATTERN.fullmatch(org_id):
                raise AuthenticationError("Invalid workspace identifier in token")
            return org_id, org_role
        if self._require_org:
            raise AuthenticationError("Organization claim is required")
        return _derive_personal_workspace(sub), org_role

    def _decode_claims(self, token: str) -> dict[str, Any]:
        """Verify signature, issuer, expiry and (optionally) audience; return the claims."""
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
        except (PyJWKClientError, PyJWTError) as exc:
            raise AuthenticationError("Unable to resolve signing key") from exc
        decode_kwargs: dict[str, Any] = {
            "algorithms": ["RS256"],
            "issuer": self._issuer,
            "options": {
                "require": _REQUIRED_CLAIMS,
                "verify_aud": self._audience is not None,
            },
        }
        if self._audience is not None:
            decode_kwargs["audience"] = self._audience
        try:
            decoded: dict[str, Any] = jwt.decode(token, signing_key.key, **decode_kwargs)
        except PyJWTError as exc:
            raise AuthenticationError("Invalid bearer token") from exc
        return decoded

    def _check_authorized_party(self, claims: dict[str, Any]) -> None:
        if not self._authorized_parties:
            return
        azp = claims.get("azp")
        if not isinstance(azp, str) or azp not in self._authorized_parties:
            raise AuthenticationError("Token authorized party is not allowed")

    def verify_bearer_token(self, token: str) -> AuthPrincipal:
        if not token or not token.strip():
            raise AuthenticationError("Bearer token must not be empty")

        claims = self._decode_claims(token)
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise AuthenticationError("Token subject claim is missing")
        self._check_authorized_party(claims)
        workspace_id, org_role = self._extract_org_and_workspace(claims, subject)
        email_raw = claims.get("email")
        email = email_raw if isinstance(email_raw, str) and email_raw else None

        return AuthPrincipal(
            user_id=subject,
            workspace_id=workspace_id,
            email=email,
            org_role=org_role,
        )
