"""Shared fixtures and schema validator for Stage 10 export tests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from apps.api.export_dto import ExportResponse
from packages.adapters.publication_composer import ComicPublicationComposer
from packages.core.domain import (
    ComposeRequest,
    PublicationDocument,
    publication_to_dict,
)
from tests.unit.compose_fixtures import (
    JOB_ID,
    PRJ_ID,
    WS_ID,
    sample_page_plan,
    sample_stylized,
)

EXPORT_SCHEMA_PATH = Path("packages/schemas/export.v1.json")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def build_sample_publication() -> PublicationDocument:
    """Build a deterministic PublicationDocument v1.0 with English and Hindi bubbles."""
    plan_key = f"{WS_ID}/{PRJ_ID}/page-plans/{JOB_ID}/plan.v1.json"
    plan = sample_page_plan()
    stylized = sample_stylized(plan_key)
    composer = ComicPublicationComposer()
    result = composer.compose(
        ComposeRequest(
            job_id=JOB_ID,
            workspace_id=WS_ID,
            project_id=PRJ_ID,
            page_plan_key=plan_key,
            stylized_key=f"{WS_ID}/{PRJ_ID}/stylized/{JOB_ID}/stylized.v1.json",
            cache_key="a" * 64,
            panel_bucket="cxl-panel-assets-dev",
            page_plan=plan,
            stylized=stylized,
        )
    )
    return result.document


def write_sample_panel_jpegs(publication: PublicationDocument, dest_dir: Path) -> dict[str, Path]:
    """Write minimal JPEG-like bytes for every panel in the publication."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    panel_images: dict[str, Path] = {}
    for page in publication.pages:
        for panel in page.panels:
            path = dest_dir / f"{panel.panel_id}.jpg"
            path.write_bytes(b"\xff\xd8\xff\xe0" + panel.panel_id.encode("ascii") + b"\xff\xd9")
            panel_images[panel.panel_id] = path
    return panel_images


def publication_json_bytes(publication: PublicationDocument) -> bytes:
    """Serialize a PublicationDocument to UTF-8 JSON bytes."""
    return json.dumps(publication_to_dict(publication)).encode("utf-8")


def assert_matches_export_schema(payload: dict[str, Any]) -> None:
    """Verify payload conforms to packages/schemas/export.v1.json and ExportResponse DTO."""
    schema = json.loads(EXPORT_SCHEMA_PATH.read_text(encoding="utf-8"))
    required = set(schema["required"])
    assert set(payload.keys()) == required
    assert payload["schema_version"] == "1.0"
    assert payload["target"] in {"print", "screen"}
    assert 72 <= payload["dpi"] <= 600
    assert payload["page_count"] >= 1
    assert isinstance(payload["artifacts"], list) and len(payload["artifacts"]) >= 1
    art_required = set(schema["properties"]["artifacts"]["items"]["required"])
    for art in payload["artifacts"]:
        assert set(art.keys()) == art_required
        assert art["format"] in {"pdf", "png", "zip"}
        assert art["size_bytes"] >= 1
        assert _SHA256_RE.match(art["sha256"])
        assert art["page_count"] >= 1
    ExportResponse.model_validate(payload)
