"""Unit tests for font resolution and base64 @font-face embedding (Stage 10)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from apps.worker.config import WorkerSettings
from apps.worker.wiring import _build_publication_exporter
from packages.adapters.publication_exporter import render_publication_html
from packages.adapters.publication_exporter.adapter import (
    PlaywrightPublicationExporter,
    StubPublicationExporter,
)
from packages.adapters.publication_exporter.font_embed import (
    FontFace,
    FontNotFoundError,
    font_face_css,
    required_font_families,
    resolve_font_faces,
)
from packages.core.domain import ExportRequest
from packages.core.errors import PublicationExportError
from tests.unit.export_fixtures import build_sample_publication
from tests.unit.font_fixtures import write_fake_fonts


def test_required_families_cover_typography_and_bubbles() -> None:
    families = required_font_families(build_sample_publication())
    assert {"Comic Neue", "Baloo 2", "Inter"} <= set(families)
    assert len(families) == len(set(families))


def test_resolve_picks_regular_bold_and_variable_faces(tmp_path: Path) -> None:
    root = write_fake_fonts(tmp_path)
    faces = resolve_font_faces(("Comic Neue", "Baloo 2"), (root,))
    by_family = {(f.family, f.weight) for f in faces}
    assert ("Comic Neue", "400") in by_family
    assert ("Comic Neue", "700") in by_family
    assert ("Baloo 2", "100 900") in by_family
    assert ("Noto Sans Devanagari", "400") in by_family  # optional fallback


def test_resolve_skips_other_weights_and_lookalike_families(tmp_path: Path) -> None:
    root = write_fake_fonts(tmp_path)
    faces = resolve_font_faces(("Inter",), (root,))
    paths = {f.path.name for f in faces if f.family == "Inter"}
    assert paths == {"Inter-Regular.ttf"}  # no Light, no Inter Tight


def test_resolve_raises_non_retryable_error_for_missing_family(tmp_path: Path) -> None:
    root = write_fake_fonts(tmp_path, names=("inter/Inter-Regular.ttf",))
    with pytest.raises(FontNotFoundError, match="Baloo 2") as info:
        resolve_font_faces(("Inter", "Baloo 2"), (root,))
    assert isinstance(info.value, PublicationExportError)
    assert info.value.retryable is False


def test_font_face_css_inlines_data_uri_and_weight(tmp_path: Path) -> None:
    root = write_fake_fonts(tmp_path)
    css = font_face_css(resolve_font_faces(("Comic Neue",), (root,)))
    assert "@font-face" in css
    assert "font-family: 'Comic Neue'" in css
    assert "font-weight: 700" in css
    assert base64.b64encode(b"\x00\x01\x00\x00fake-font").decode() in css
    assert "format('opentype')" in css


def test_html_embeds_font_css_only_when_given(tmp_path: Path) -> None:
    pub = build_sample_publication()
    plain = render_publication_html(pub, {})
    assert "@font-face" not in plain
    faces = resolve_font_faces(required_font_families(pub), (write_fake_fonts(tmp_path),))
    embedded = render_publication_html(pub, {}, font_css=font_face_css(faces))
    assert "@font-face" in embedded
    assert embedded.index("@font-face") < embedded.index(".comic-page")


def test_playwright_exporter_fails_fast_without_fonts(tmp_path: Path) -> None:
    exporter = PlaywrightPublicationExporter(font_dirs=(tmp_path / "none",))
    request = ExportRequest(
        publication=build_sample_publication(),
        panel_images={},
        output_dir=tmp_path / "out",
        formats=("pdf",),
    )
    with pytest.raises(FontNotFoundError):
        exporter.export(request)


def test_stub_exporter_needs_no_fonts(tmp_path: Path) -> None:
    result = StubPublicationExporter().export(
        ExportRequest(
            publication=build_sample_publication(),
            panel_images={},
            output_dir=tmp_path,
            formats=("zip",),
        )
    )
    assert result.files[0].format == "zip"


def test_worker_wiring_passes_font_dirs_and_chromium_path(tmp_path: Path) -> None:
    cfg = WorkerSettings(
        exporter_backend="playwright",
        exporter_font_dirs=f"{tmp_path}:/opt/fonts",
        exporter_chromium_path="/usr/bin/chromium",
    )
    exporter = _build_publication_exporter(cfg)
    assert isinstance(exporter, PlaywrightPublicationExporter)
    assert exporter._font_dirs == (tmp_path, Path("/opt/fonts"))
    assert exporter._chromium_path == "/usr/bin/chromium"


def test_font_face_css_strips_css_breaking_characters_from_family(tmp_path: Path) -> None:
    font = tmp_path / "x.ttf"
    font.write_bytes(b"fontbytes")
    css = font_face_css((FontFace("In'ter}\\", font, "400", "normal"),))
    assert "font-family: 'Inter'" in css
