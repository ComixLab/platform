"""Helpers shared by every stage handler (payload access, hashing, JSON artifact upload)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from packages.core.domain import StageMessage
from packages.core.ports import StoragePort

_HASH_CHUNK_BYTES = 1_048_576


def payload_str(message: StageMessage, name: str) -> str:
    """Return a stripped string payload field ('' when absent)."""
    return str(message.payload.get(name, "")).strip()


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
