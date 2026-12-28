"""Vendor-neutral domain errors shared by adapters and delivery shells."""

from __future__ import annotations


class PersistenceError(RuntimeError):
    """Persistence failure raised by repository adapters; never carries vendor types."""


class AuthenticationError(RuntimeError):
    """Authentication failure raised by auth adapters; never carries vendor types."""


class MediaProcessingError(RuntimeError):
    """Media inspection or transcoding failure raised by media adapters."""


class MediaInputError(MediaProcessingError):
    """Media tool rejected the input itself (e.g. ffprobe exit != 0: corrupt or unreadable file)."""


class MediaAnalysisError(RuntimeError):
    """Retryable visual analysis failure raised by media analysis adapters."""


class PanelStylizationError(RuntimeError):
    """Retryable panel stylization failure raised by panel stylizer adapters."""


class PublicationCompositionError(RuntimeError):
    """Publication composition failure raised by publication composer adapters."""


class PublicationExportError(RuntimeError):
    """Publication export failure raised by publication exporter adapters.

    ``retryable`` False marks deterministic failures (bad request, missing dependency) that a
    queue redelivery cannot fix; the export stage maps those to a permanent stage failure.
    """

    retryable: bool = True


class PublicationExportConfigError(PublicationExportError):
    """Deterministic export failure: invalid request or exporter backend not usable."""

    retryable = False


class JobNotFoundError(RuntimeError):
    """Queued message references a job that does not exist (poison message)."""


class FailureNotRecordedError(RuntimeError):
    """A stage failed and the FAILED state could not be persisted; keep the message."""


class PermanentStageError(RuntimeError):
    """Non-retryable stage failure (invalid input, tenant mismatch, corrupt media)."""


class TranscriptionError(RuntimeError):
    """Retryable speech-to-text failure raised by transcription adapters."""


class StorageObjectNotFoundError(FileNotFoundError):
    """Requested object key does not exist in object storage."""
