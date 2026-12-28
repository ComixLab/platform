"""Stage 10 publication exporter adapters: Stub and headless Playwright Chromium."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Literal

from packages.adapters.publication_exporter.font_embed import (
    font_face_css,
    required_font_families,
    resolve_font_faces,
)
from packages.adapters.publication_exporter.html_renderer import render_publication_html
from packages.adapters.publication_exporter.stub_bytes import (
    build_export_zip,
    build_minimal_pdf,
    build_minimal_png,
    build_rendered_file,
)
from packages.core.domain import (
    ExportFormat,
    ExportRenderResult,
    ExportRequest,
    RenderedExportFile,
)
from packages.core.errors import PublicationExportConfigError, PublicationExportError
from packages.core.ports import PublicationExporterPort

_CHROMIUM_ARGS = ("--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu")


def _validate_request(request: ExportRequest) -> tuple[ExportFormat, ...]:
    if not request.publication.pages:
        raise PublicationExportConfigError("Publication has no pages to export")
    if not request.formats:
        raise PublicationExportConfigError("At least one export format is required")
    request.output_dir.mkdir(parents=True, exist_ok=True)
    return tuple(dict.fromkeys(request.formats))


class StubPublicationExporter:
    """Deterministic exporter emitting valid PDF/PNG/ZIP bytes without Chromium."""

    def __init__(self, *, exporter_id: str = "stub/export-v1") -> None:
        self._exporter_id = exporter_id

    @property
    def exporter_id(self) -> str:
        return self._exporter_id

    def export(self, request: ExportRequest) -> ExportRenderResult:
        formats = _validate_request(request)
        html_content = render_publication_html(
            request.publication, request.panel_images, target=request.target
        )
        page_count = len(request.publication.pages)
        page_pngs = [(p.page_number - 1, build_minimal_png()) for p in request.publication.pages]
        rendered: list[RenderedExportFile] = []
        for fmt in formats:
            out_path = request.output_dir / f"export.{fmt}"
            if fmt == "pdf":
                out_path.write_bytes(
                    build_minimal_pdf(page_count, title=request.publication.publication_id)
                )
            elif fmt == "png":
                out_path.write_bytes(page_pngs[0][1])
            elif fmt == "zip":
                build_export_zip(
                    out_path,
                    html_content=html_content,
                    publication=request.publication,
                    page_pngs=page_pngs,
                )
            rendered.append(
                build_rendered_file(
                    fmt, out_path, page_count=1 if fmt == "png" else page_count
                )
            )
        return ExportRenderResult(exporter_id=self._exporter_id, files=tuple(rendered))


class PlaywrightPublicationExporter:
    """Headless Chromium exporter rendering shared HTML/CSS/SVG comic pages."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 300.0,
        exporter_id: str = "playwright/chromium-v1",
        font_dirs: tuple[Path, ...] = (),
        chromium_executable_path: str | None = None,
    ) -> None:
        self._timeout_ms = int(timeout_seconds * 1000)
        self._exporter_id = exporter_id
        self._font_dirs = font_dirs
        self._chromium_path = chromium_executable_path or None

    @property
    def exporter_id(self) -> str:
        return self._exporter_id

    def _load_sync_playwright(self) -> Any:
        try:
            module = importlib.import_module("playwright.sync_api")
            return module.sync_playwright
        except (ImportError, AttributeError) as exc:
            raise PublicationExportConfigError(
                "Playwright is not installed; install playwright+chromium or use stub backend"
            ) from exc

    def _render_with_page(
        self,
        page: Any,
        request: ExportRequest,
        formats: tuple[ExportFormat, ...],
        html_content: str,
    ) -> tuple[RenderedExportFile, ...]:
        page_count = len(request.publication.pages)
        page_pngs: list[tuple[int, bytes]] = []
        if "png" in formats or "zip" in formats:
            locator = page.locator(".comic-page")
            for idx, pub_page in enumerate(request.publication.pages):
                png_bytes = bytes(locator.nth(idx).screenshot(type="png", timeout=self._timeout_ms))
                page_pngs.append((pub_page.page_number - 1, png_bytes))
        rendered: list[RenderedExportFile] = []
        for fmt in formats:
            out_path = request.output_dir / f"export.{fmt}"
            if fmt == "pdf":
                page.pdf(path=str(out_path), print_background=True, prefer_css_page_size=True)
            elif fmt == "png":
                out_path.write_bytes(page_pngs[0][1])
            elif fmt == "zip":
                build_export_zip(
                    out_path,
                    html_content=html_content,
                    publication=request.publication,
                    page_pngs=page_pngs,
                )
            rendered.append(
                build_rendered_file(
                    fmt, out_path, page_count=1 if fmt == "png" else page_count
                )
            )
        return tuple(rendered)

    def export(self, request: ExportRequest) -> ExportRenderResult:
        formats = _validate_request(request)
        faces = resolve_font_faces(required_font_families(request.publication), self._font_dirs)
        html_content = render_publication_html(
            request.publication,
            request.panel_images,
            target=request.target,
            font_css=font_face_css(faces),
        )
        html_path: Path = request.output_dir / "comic.html"
        html_path.write_text(html_content, encoding="utf-8")
        sync_playwright = self._load_sync_playwright()
        spec = request.publication.page_spec
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=list(_CHROMIUM_ARGS),
                    executable_path=self._chromium_path,
                )
                try:
                    page = browser.new_page(
                        viewport={"width": spec.width_px, "height": spec.height_px}
                    )
                    page.goto(html_path.as_uri(), wait_until="load", timeout=self._timeout_ms)
                    page.evaluate("document.fonts.ready.then(() => true)")
                    files = self._render_with_page(page, request, formats, html_content)
                finally:
                    browser.close()
        except PublicationExportError:
            raise
        except Exception as exc:
            raise PublicationExportError(f"Playwright export failed: {exc}") from exc
        return ExportRenderResult(exporter_id=self._exporter_id, files=files)


def build_publication_exporter(
    backend: Literal["stub", "playwright"],
    *,
    timeout_seconds: float = 300.0,
    font_dirs: tuple[Path, ...] = (),
    chromium_executable_path: str | None = None,
) -> PublicationExporterPort:
    """Build the configured Stage 10 publication exporter adapter."""
    if backend == "stub":
        return StubPublicationExporter()
    if backend == "playwright":
        return PlaywrightPublicationExporter(
            timeout_seconds=timeout_seconds,
            font_dirs=font_dirs,
            chromium_executable_path=chromium_executable_path,
        )
    raise ValueError(f"Unsupported publication exporter backend: {backend}")
