"""Pure-Python deterministic PDF, PNG, and ZIP helpers for Stage 10 export adapters."""

from __future__ import annotations

import hashlib
import json
import struct
import zipfile
import zlib
from pathlib import Path

from packages.core.domain import (
    EXPORT_CONTENT_TYPES,
    ExportFormat,
    PublicationDocument,
    RenderedExportFile,
    publication_to_dict,
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PDF_DEFAULT_WIDTH_PT = 595
_PDF_DEFAULT_HEIGHT_PT = 842


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def build_minimal_png(width: int = 16, height: int = 16) -> bytes:
    """Return a valid RGB PNG image of the requested dimensions."""
    w = max(1, min(width, 64))
    h = max(1, min(height, 64))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    row = b"\x00" + (b"\xf8\xf9\xfa" * w)
    compressed = zlib.compress(row * h, level=6)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def _pdf_objects(page_count: int, title: str) -> tuple[list[bytes], int]:
    count = max(1, page_count)
    safe_title = title.replace("(", "[").replace(")", "]").replace("\\", "/")
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {count} >>\nendobj\n".encode("ascii"),
    ]
    for i in range(count):
        page_obj = (
            f"{3 + i} 0 obj\n<< /Type /Page /Parent 2 0 R "
            f"/MediaBox [0 0 {_PDF_DEFAULT_WIDTH_PT} {_PDF_DEFAULT_HEIGHT_PT}] >>\nendobj\n"
        )
        objects.append(page_obj.encode("ascii"))
    info_num = 3 + count
    objects.append(
        f"{info_num} 0 obj\n<< /Title ({safe_title}) >>\nendobj\n".encode("latin-1", "replace")
    )
    return objects, info_num


def build_minimal_pdf(page_count: int, *, title: str = "ComixLab Export") -> bytes:
    """Return a minimal valid multi-page PDF 1.4 byte stream."""
    objects, info_num = _pdf_objects(page_count, title)
    body = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_pos = len(body)
    xref = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"]
    xref.extend(f"{off:010d} 00000 n \n" for off in offsets)
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {info_num} 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    )
    body.extend("".join(xref).encode("ascii"))
    body.extend(trailer.encode("ascii"))
    return bytes(body)


def build_export_zip(
    dest_path: Path,
    *,
    html_content: str,
    publication: PublicationDocument,
    page_pngs: list[tuple[int, bytes]],
) -> None:
    """Write a deterministic ZIP archive containing comic.html, publication.json, and page PNGs."""
    pub_json = json.dumps(publication_to_dict(publication), indent=2, ensure_ascii=False)
    with zipfile.ZipFile(dest_path, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("comic.html", html_content.encode("utf-8"))
        archive.writestr("publication.v1.json", pub_json.encode("utf-8"))
        for page_index, png_bytes in page_pngs:
            archive.writestr(f"pages/page-{page_index + 1:03d}.png", png_bytes)


def build_rendered_file(
    fmt: ExportFormat, local_path: Path, *, page_count: int
) -> RenderedExportFile:
    """Hash and stat a rendered local export file into a RenderedExportFile record."""
    data = local_path.read_bytes()
    return RenderedExportFile(
        format=fmt,
        local_path=local_path,
        content_type=EXPORT_CONTENT_TYPES[fmt],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=page_count,
    )
