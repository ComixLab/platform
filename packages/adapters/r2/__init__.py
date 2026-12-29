"""Cloudflare R2 (S3-compatible) StoragePort adapter."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from packages.core.domain import CompletedPart, MultipartUploadInit, PresignedPart
from packages.core.errors import PersistenceError, StorageObjectNotFoundError

_BAD_PART_CODES = frozenset({"InvalidPart", "InvalidPartOrder", "EntityTooSmall", "MalformedXML"})


def _error_code(exc: Exception) -> str:
    """Return the S3 error code carried by a botocore ClientError, or an empty string."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", ""))
    return ""


class CloudflareR2StorageAdapter:
    """StoragePort adapter for Cloudflare R2 or local MinIO via boto3."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        access_key_id: str,
        secret_access_key: str,
        region_name: str = "auto",
    ) -> None:
        try:
            import boto3  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError("Install boto3 to use CloudflareR2StorageAdapter") from exc

        self._s3: Any = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region_name,
        )

    def presign_download(
        self, *, bucket: str, object_key: str, expires_in_seconds: int, filename: str
    ) -> str:
        disposition = f'attachment; filename="{filename}"'
        return str(
            self._s3.generate_presigned_url(
                ClientMethod="get_object",
                Params={
                    "Bucket": bucket,
                    "Key": object_key,
                    "ResponseContentDisposition": disposition,
                },
                ExpiresIn=expires_in_seconds,
            )
        )

    def _presign_part(
        self, bucket: str, object_key: str, upload_id: str, part_number: int, expires_in: int
    ) -> str:
        return str(
            self._s3.generate_presigned_url(
                ClientMethod="upload_part",
                Params={
                    "Bucket": bucket,
                    "Key": object_key,
                    "UploadId": upload_id,
                    "PartNumber": part_number,
                },
                ExpiresIn=expires_in,
            )
        )

    def init_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        content_type: str,
        size_bytes: int,
        part_size_bytes: int,
    ) -> MultipartUploadInit:
        created = self._s3.create_multipart_upload(
            Bucket=bucket,
            Key=object_key,
            ContentType=content_type,
        )
        upload_id = str(created["UploadId"])
        part_count = max(1, math.ceil(size_bytes / part_size_bytes))
        expires_in = 3600
        parts = [
            PresignedPart(
                part_number=index,
                upload_url=self._presign_part(bucket, object_key, upload_id, index, expires_in),
            )
            for index in range(1, part_count + 1)
        ]
        return MultipartUploadInit(
            upload_id=upload_id,
            bucket=bucket,
            object_key=object_key,
            expires_in_seconds=expires_in,
            parts=parts,
        )

    def complete_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> int:
        sorted_parts = sorted(parts, key=lambda part: part.part_number)
        try:
            self._s3.complete_multipart_upload(
                Bucket=bucket,
                Key=object_key,
                UploadId=upload_id,
                MultipartUpload={
                    "Parts": [{"PartNumber": p.part_number, "ETag": p.etag} for p in sorted_parts]
                },
            )
        except Exception as exc:
            code = _error_code(exc)
            if code == "NoSuchUpload":
                raise KeyError(f"Unknown upload_id: {upload_id}") from exc
            if code in _BAD_PART_CODES:
                raise ValueError(f"Multipart parts rejected: {code}") from exc
            raise PersistenceError(f"R2 multipart completion failed for {object_key}") from exc
        head = self._s3.head_object(Bucket=bucket, Key=object_key)
        return int(head["ContentLength"])

    def abort_multipart_upload(
        self,
        *,
        bucket: str,
        object_key: str,
        upload_id: str,
    ) -> None:
        self._s3.abort_multipart_upload(
            Bucket=bucket,
            Key=object_key,
            UploadId=upload_id,
        )

    def download_file(self, *, bucket: str, object_key: str, dest_path: Path) -> int:
        try:
            self._s3.download_file(bucket, object_key, str(dest_path))
        except Exception as exc:
            if _error_code(exc) in {"404", "NoSuchKey", "NotFound"}:
                raise StorageObjectNotFoundError(
                    f"Object not found: {bucket}/{object_key}"
                ) from exc
            raise PersistenceError(f"R2 download failed for {object_key}") from exc
        return dest_path.stat().st_size

    def object_exists(self, *, bucket: str, object_key: str) -> bool:
        try:
            self._s3.head_object(Bucket=bucket, Key=object_key)
        except Exception as exc:
            if _error_code(exc) in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise PersistenceError(f"R2 lookup failed for {object_key}") from exc
        return True

    def upload_file(
        self,
        *,
        bucket: str,
        object_key: str,
        src_path: Path,
        content_type: str,
    ) -> int:
        try:
            self._s3.upload_file(
                str(src_path),
                bucket,
                object_key,
                ExtraArgs={"ContentType": content_type},
            )
        except Exception as exc:
            raise PersistenceError(f"R2 upload failed for {object_key}") from exc
        return src_path.stat().st_size
