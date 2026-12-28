"""Unit tests for Stage 10 HTML/CSS/SVG renderer and Stub/Playwright exporter adapters."""

from __future__ import annotations

import importlib.util
import re
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from packages.adapters.publication_exporter import (
    PlaywrightPublicationExporter,
    StubPublicationExporter,
    build_publication_exporter,
    render_publication_html,
)
from packages.core.domain import ExportRequest
from packages.core.errors import PublicationExportError
from tests.unit.export_fixtures import build_sample_publication, write_sample_panel_jpegs


def test_html_renderer_embeds_panels_svg_bubbles_and_devanagari(tmp_path: Path) -> None:
    pub = build_sample_publication()
    images = write_sample_panel_jpegs(pub, tmp_path / "panels")
    html_out = render_publication_html(pub, images, target="print")

    assert "<!DOCTYPE html>" in html_out
    assert "Comic Neue" in html_out
    assert "Baloo 2" in html_out
    assert "data:image/jpeg;base64," in html_out
    assert '<svg class="bubble-svg"' in html_out
    assert "print-color-adjust: exact" in html_out
    assert "नमस्ते" in html_out


def test_html_renderer_escapes_unsafe_text(tmp_path: Path) -> None:
    pub = build_sample_publication()
    # Replace first bubble text with HTML/script injection payload.
    first_page = pub.pages[0]
    first_panel = first_page.panels[0]
    first_bubble = first_panel.bubbles[0]
    from dataclasses import replace

    unsafe_bubble = replace(first_bubble, text="<script>alert(1)</script>")
    unsafe_panel = replace(first_panel, bubbles=(unsafe_bubble, *first_panel.bubbles[1:]))
    unsafe_page = replace(first_page, panels=(unsafe_panel, *first_page.panels[1:]))
    unsafe_pub = replace(pub, pages=(unsafe_page, *pub.pages[1:]))

    html_out = render_publication_html(unsafe_pub, {}, target="screen")
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert 'class="panel-placeholder"' in html_out


def test_stub_exporter_writes_valid_pdf_png_and_zip(tmp_path: Path) -> None:
    pub = build_sample_publication()
    images = write_sample_panel_jpegs(pub, tmp_path / "panels")
    exporter = build_publication_exporter("stub")
    result = exporter.export(
        ExportRequest(
            publication=pub,
            panel_images=images,
            output_dir=tmp_path / "out",
            formats=("pdf", "png", "zip"),
            target="print",
        )
    )
    assert result.exporter_id == "stub/export-v1"
    by_fmt = {f.format: f for f in result.files}
    assert set(by_fmt.keys()) == {"pdf", "png", "zip"}
    assert by_fmt["pdf"].local_path.read_bytes().startswith(b"%PDF-1.4")
    assert by_fmt["png"].local_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with zipfile.ZipFile(by_fmt["zip"].local_path, "r") as zf:
        names = set(zf.namelist())
        assert {"comic.html", "publication.v1.json", "pages/page-001.png"}.issubset(names)


def test_stub_exporter_rejects_empty_formats(tmp_path: Path) -> None:
    pub = build_sample_publication()
    exporter = StubPublicationExporter()
    with pytest.raises(PublicationExportError, match="format"):
        exporter.export(
            ExportRequest(publication=pub, panel_images={}, output_dir=tmp_path, formats=())
        )


def test_playwright_exporter_raises_clear_error_when_playwright_missing(tmp_path: Path) -> None:
    pub = build_sample_publication()
    exporter = PlaywrightPublicationExporter(timeout_seconds=15.0)
    with (
        patch("importlib.import_module", side_effect=ImportError("no playwright")),
        pytest.raises(PublicationExportError, match="Playwright is not installed"),
    ):
        exporter.export(
            ExportRequest(
                publication=pub,
                panel_images={},
                output_dir=tmp_path / "pw",
                formats=("pdf",),
            )
        )


def test_playwright_exporter_invokes_chromium_pdf_and_screenshots(tmp_path: Path) -> None:
    pub = build_sample_publication()
    exporter = build_publication_exporter("playwright", timeout_seconds=30.0)
    fake_page = MagicMock()
    fake_locator = MagicMock()
    fake_locator.nth.return_value.screenshot.return_value = b"\x89PNG\r\n\x1a\nfake"
    fake_page.locator.return_value = fake_locator

    def _fake_pdf(*, path: str, **_kwargs: object) -> None:
        Path(path).write_bytes(b"%PDF-1.4\n%%EOF\n")

    fake_page.pdf.side_effect = _fake_pdf
    fake_browser = MagicMock()
    fake_browser.new_page.return_value = fake_page
    fake_pw = MagicMock()
    fake_pw.chromium.launch.return_value = fake_browser
    fake_cm = MagicMock()
    fake_cm.__enter__.return_value = fake_pw
    fake_mod = MagicMock()
    fake_mod.sync_playwright.return_value = fake_cm

    with patch("importlib.import_module", return_value=fake_mod):
        result = exporter.export(
            ExportRequest(
                publication=pub,
                panel_images={},
                output_dir=tmp_path / "pw_ok",
                formats=("pdf", "png", "zip"),
            )
        )
    assert result.exporter_id == "playwright/chromium-v1"
    assert len(result.files) == 3
    fake_browser.close.assert_called_once()


def test_print_stylesheet_zooms_pages_to_css_pixel_scale() -> None:
    pub = build_sample_publication()
    html_doc = render_publication_html(pub, {}, target="print")
    expected = f"zoom: {96.0 / pub.page_spec.dpi:.6f}"
    assert f"@media print {{ .comic-page {{ {expected}; }} }}" in html_doc


@pytest.mark.skipif(
    importlib.util.find_spec("playwright") is None, reason="playwright not installed"
)
def test_real_chromium_pdf_has_one_sheet_per_publication_page(tmp_path: Path) -> None:
    pub = build_sample_publication()
    exporter = build_publication_exporter("playwright", timeout_seconds=60.0)
    result = exporter.export(
        ExportRequest(publication=pub, panel_images={}, output_dir=tmp_path, formats=("pdf",))
    )
    pdf_bytes = result.files[0].local_path.read_bytes()
    sheets = len(re.findall(rb"/Type\s*/Page[^s]", pdf_bytes))
    assert sheets == len(pub.pages)
