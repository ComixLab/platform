"""Vendor-neutral domain errors shared by adapters and delivery shells."""

from __future__ import annotations


class PersistenceError(RuntimeError):
    """Persistence failure raised by repository adapters; never carries vendor types."""
