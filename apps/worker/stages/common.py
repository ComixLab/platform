"""Helpers shared by every stage handler (payload access, hashing, JSON artifact upload)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from packages.core.domain import StageMessage, is_tenant_job_artifact_key
from packages.core.errors import PermanentStageError, StorageObjectNotFoundError
from packages.core.ports import StoragePort

_HASH_CHUNK_BYTES = 1_048_576


def payload_str(message: StageMessage, name: str) -> str:
    """Return a stripped string payload field ('' when absent)."""
    return str(message.payload.get(name, "")).strip()


def require_artifact_key(message: StageMessage, field: str, category: str) -> str:
    """Return payload ``field`` if it is a key of ``category`` under this message's job."""
    key = payload_str(message, field)
    if not key or not is_tenant_job_artifact_key(
        message.workspace_id, message.project_id, message.job_id, category, key
    ):
        raise PermanentStageError(f"Invalid or missing {field}: {key!r}")
    return key


def download_json_object(
    storage: StoragePort, *, bucket: str, key: str, dest: Path
) -> dict[str, Any]:
    """Download a JSON-object artifact; missing/corrupt input is a permanent failure."""
    try:
        storage.download_file(bucket=bucket, object_key=key, dest_path=dest)
    except (StorageObjectNotFoundError, FileNotFoundError) as exc:
        raise PermanentStageError(f"Missing upstream artifact: {key}") from exc
    try:
        parsed = json.loads(dest.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PermanentStageError(f"Corrupt JSON artifact {key}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise PermanentStageError(f"Expected JSON object in artifact {key}")
    return parsed


def sha256_files(paths: tuple[Path, ...], *salts: str) -> str:
    """Hash the bytes of ``paths`` in order, then fold in ``salts`` (input-set cache key)."""
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.read_bytes())
    for salt in salts:
        digest.update(salt.encode("utf-8"))
    return digest.hexdigest()


def sha256_digest(path: Path, *salts: str) -> str:
    """Stream-hash a file, then fold in ``salts`` so settings changes invalidate the key."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    for salt in salts:
        digest.update(salt.encode("utf-8"))
    return digest.hexdigest()


def upload_json_document(
    storage: StoragePort,
    *,
    bucket: str,
    object_key: str,
    document: Any,
    work_dir: Path,
) -> None:
    """Serialize a dataclass/dict document to UTF-8 JSON and upload it as application/json."""
    is_record = dataclasses.is_dataclass(document) and not isinstance(document, type)
    payload = dataclasses.asdict(document) if is_record else document
    path = work_dir / Path(object_key).name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    storage.upload_file(
        bucket=bucket,
        object_key=object_key,
        src_path=path,
        content_type="application/json",
    )
