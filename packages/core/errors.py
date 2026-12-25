"""Vendor-neutral domain errors shared by adapters and delivery shells."""

from __future__ import annotations


class PersistenceError(RuntimeError):
    """Persistence failure raised by repository adapters; never carries vendor types."""


class AuthenticationError(RuntimeError):
    """Authentication failure raised by auth adapters; never carries vendor types."""


class MediaProcessingError(RuntimeError):
    """Media inspection or transcoding failure raised by media adapters."""
