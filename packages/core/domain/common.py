"""Shared timestamp helper and caller identity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class AuthPrincipal:
    """Authenticated caller identity resolved from request credentials."""

    user_id: str
    workspace_id: str
    email: str | None = None
    org_role: str | None = None
