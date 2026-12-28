"""Tenant-isolated object-key construction and validation."""

from __future__ import annotations

import re

MAX_FILENAME_LENGTH = 255
_FIRST_PRINTABLE_ORD = 32
_DELETE_ORD = 127
UPLOAD_TOKEN_LENGTH = 12


MAX_OBJECT_KEY_LENGTH = 1024


WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _is_control_char(ch: str) -> bool:
    return ord(ch) < _FIRST_PRINTABLE_ORD or ord(ch) == _DELETE_ORD


def _is_safe_leaf(name: str) -> bool:
    """A single non-reserved file name: no separators, control characters, or excess length."""
    if not name or name in {".", ".."} or len(name) > MAX_FILENAME_LENGTH:
        return False
    return not any(ch in "/\\" or _is_control_char(ch) for ch in name)


def _leaf_under(prefix: str, object_key: str) -> str | None:
    """Return the part of ``object_key`` after ``prefix``, or None if it is not under it."""
    if not object_key or len(object_key) > MAX_OBJECT_KEY_LENGTH:
        return None
    return object_key[len(prefix) :] if object_key.startswith(prefix) else None


def build_tenant_object_key(
    workspace_id: str, project_id: str, filename: str, *, upload_token: str = ""
) -> str:
    """Build a tenant-isolated object key prefixed with <workspace_id>/<project_id>/.

    A per-upload ``upload_token`` segment stops a same-name re-upload from silently
    replacing an already validated source object.
    """
    safe_name = filename.strip().replace("\\", "/").split("/")[-1]
    if not safe_name or safe_name in {".", ".."}:
        raise ValueError("filename must not be empty")
    if len(safe_name) > MAX_FILENAME_LENGTH:
        raise ValueError("filename is too long")
    if any(_is_control_char(ch) for ch in safe_name):
        raise ValueError("filename contains control characters")
    token = f"{upload_token}/" if upload_token else ""
    return f"{workspace_id}/{project_id}/source/{token}{safe_name}"


def is_tenant_source_key(workspace_id: str, project_id: str, object_key: str) -> bool:
    """Return True only if ``object_key`` lives under this tenant's project source prefix.

    Clients echo object keys back on complete/abort; without this check they could
    reference another tenant's objects.
    """
    name = _leaf_under(f"{workspace_id}/{project_id}/source/", object_key)
    if name is None:
        return False
    # Keys are always '<prefix><single filename>' (see build_tenant_object_key), so the
    # remainder must be one non-reserved name with no separators or control characters.
    token, sep, rest = name.partition("/")
    if sep:  # optional single per-upload token segment: <12 hex>/<name>
        if len(token) != UPLOAD_TOKEN_LENGTH or any(c not in "0123456789abcdef" for c in token):
            return False
        name = rest
    return _is_safe_leaf(name)


def working_prefix(workspace_id: str, project_id: str, job_id: str) -> str:
    """Return the object-key prefix (no trailing slash) for a job's working artifacts."""
    return f"{workspace_id}/{project_id}/working/{job_id}"


def is_tenant_working_key(
    workspace_id: str,
    project_id: str,
    job_id: str,
    object_key: str,
) -> bool:
    """Return True only if ``object_key`` lives under this job's working prefix."""
    name = _leaf_under(f"{working_prefix(workspace_id, project_id, job_id)}/", object_key)
    return name is not None and _is_safe_leaf(name)


def is_tenant_working_frame_key(
    workspace_id: str,
    project_id: str,
    job_id: str,
    object_key: str,
) -> bool:
    """Return True only if ``object_key`` lives under <ws>/<prj>/working/<job>/frames/<file>."""
    name = _leaf_under(f"{working_prefix(workspace_id, project_id, job_id)}/frames/", object_key)
    return name is not None and _is_safe_leaf(name)

def is_tenant_job_artifact_key(
    workspace_id: str,
    project_id: str,
    job_id: str,
    category: str,
    object_key: str,
) -> bool:
    """Return True only if ``object_key`` lives under <ws>/<project>/<category>/<job>/<file>."""
    name = _leaf_under(f"{workspace_id}/{project_id}/{category}/{job_id}/", object_key)
    return name is not None and _is_safe_leaf(name)
