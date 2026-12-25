"""Development header-mode auth adapter that rejects bearer tokens."""

from __future__ import annotations

from packages.core.domain import AuthPrincipal
from packages.core.errors import AuthenticationError
from packages.core.ports import AuthProviderPort


class DevHeaderAuthAdapter(AuthProviderPort):
    """Stub auth adapter used when auth_provider='dev_header'."""

    def verify_bearer_token(self, token: str) -> AuthPrincipal:
        del token
        raise AuthenticationError("Bearer token auth is disabled in dev_header mode")
