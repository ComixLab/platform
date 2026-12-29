"""Check that a recorded export still exists in object storage (ADR-0020)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from packages.core.errors import StorageObjectNotFoundError
from packages.core.ports import StoragePort


def export_is_intact(
    storage: StoragePort, *, manifest_bucket: str, exports_bucket: str, export_key: str | None
) -> bool:
    """True when the manifest is readable and every file it lists exists.

    Other storage errors propagate: an unreachable store is not evidence that files are gone.
    """
    if not export_key:
        return False
    with tempfile.TemporaryDirectory(prefix="cxl_export_check_") as tmp_dir:
        path = Path(tmp_dir) / "export.v1.json"
        try:
            storage.download_file(bucket=manifest_bucket, object_key=export_key, dest_path=path)
            manifest = json.loads(path.read_text(encoding="utf-8"))
            keys = [str(item["object_key"]) for item in manifest["artifacts"]]
        except (StorageObjectNotFoundError, FileNotFoundError, ValueError, KeyError, TypeError):
            return False
    return bool(keys) and all(
        storage.object_exists(bucket=exports_bucket, object_key=key) for key in keys
    )
