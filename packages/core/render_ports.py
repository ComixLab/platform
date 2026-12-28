"""Hexagonal Port interfaces for Stages 9-10 (publication composition and export)."""

from __future__ import annotations

from typing import Protocol

from packages.core.domain import (
    ComposeRequest,
    ExportRenderResult,
    ExportRequest,
    PublicationComposeResult,
)


class PublicationComposerPort(Protocol):
    """Publication composer port fusing Stage 7 page plans and Stage 8 stylized panels."""

    @property
    def composer_id(self) -> str: ...

    def compose(self, request: ComposeRequest) -> PublicationComposeResult: ...


class PublicationExporterPort(Protocol):
    """Publication exporter port rendering PublicationDocument v1.0 into PDF/PNG/ZIP."""

    @property
    def exporter_id(self) -> str: ...

    def export(self, request: ExportRequest) -> ExportRenderResult: ...
