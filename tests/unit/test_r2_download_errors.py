"""CloudflareR2StorageAdapter.download_file error translation."""

from pathlib import Path
from typing import Any

import pytest

from packages.adapters.r2 import CloudflareR2StorageAdapter
from packages.core.domain import CompletedPart
from packages.core.errors import PersistenceError, StorageObjectNotFoundError


class _ClientError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response: dict[str, Any] = {"Error": {"Code": code}}


class _FakeS3:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def download_file(self, bucket: str, key: str, dest: str) -> None:
        raise self._exc


def _adapter(exc: Exception) -> CloudflareR2StorageAdapter:
    adapter = object.__new__(CloudflareR2StorageAdapter)
    adapter._s3 = _FakeS3(exc)
    return adapter


@pytest.mark.parametrize("code", ["404", "NoSuchKey", "NotFound"])
def test_missing_object_maps_to_storage_object_not_found(code: str, tmp_path: Path) -> None:
    with pytest.raises(StorageObjectNotFoundError):
        _adapter(_ClientError(code)).download_file(
            bucket="b", object_key="k", dest_path=tmp_path / "out"
        )


@pytest.mark.parametrize("exc", [_ClientError("AccessDenied"), RuntimeError("boom")])
def test_other_failures_map_to_persistence_error(exc: Exception, tmp_path: Path) -> None:
    with pytest.raises(PersistenceError):
        _adapter(exc).download_file(bucket="b", object_key="k", dest_path=tmp_path / "out")


class _CompletingS3:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def complete_multipart_upload(self, **_: Any) -> None:
        raise self._exc


def _completing(exc: Exception) -> CloudflareR2StorageAdapter:
    adapter = object.__new__(CloudflareR2StorageAdapter)
    adapter._s3 = _CompletingS3(exc)
    return adapter


def _complete(adapter: CloudflareR2StorageAdapter) -> int:
    return adapter.complete_multipart_upload(
        bucket="b", object_key="k", upload_id="u", parts=[CompletedPart(part_number=1, etag="e")]
    )


def test_complete_unknown_upload_maps_to_key_error() -> None:
    with pytest.raises(KeyError):
        _complete(_completing(_ClientError("NoSuchUpload")))


@pytest.mark.parametrize("code", ["InvalidPart", "InvalidPartOrder", "EntityTooSmall"])
def test_complete_bad_parts_map_to_value_error(code: str) -> None:
    with pytest.raises(ValueError, match=code):
        _complete(_completing(_ClientError(code)))


def test_complete_other_errors_map_to_persistence_error() -> None:
    with pytest.raises(PersistenceError):
        _complete(_completing(_ClientError("InternalError")))


class _HeadS3:
    def __init__(self, exc: Exception | None) -> None:
        self._exc = exc

    def head_object(self, **_: Any) -> None:
        if self._exc:
            raise self._exc


def _heading(exc: Exception | None) -> bool:
    adapter = object.__new__(CloudflareR2StorageAdapter)
    adapter._s3 = _HeadS3(exc)
    return adapter.object_exists(bucket="b", object_key="k")


def test_object_exists_distinguishes_missing_from_unreachable() -> None:
    assert _heading(None) is True
    assert _heading(_ClientError("404")) is False
    with pytest.raises(PersistenceError):
        _heading(_ClientError("AccessDenied"))
