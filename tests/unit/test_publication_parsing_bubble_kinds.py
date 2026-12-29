"""Stage 10 must accept every bubble kind the PublicationDocument contract allows."""

from __future__ import annotations

from typing import get_args

import pytest

from apps.worker.stages.publication_parsing import parse_publication
from packages.core.domain import BubbleKind, publication_to_dict
from tests.unit.export_fixtures import build_sample_publication


@pytest.mark.parametrize("kind", get_args(BubbleKind))
def test_parse_publication_accepts_every_contract_bubble_kind(kind: str) -> None:
    """Regression: 'shout'/'whisper' bubbles made every export fail permanently."""
    raw = publication_to_dict(build_sample_publication())
    raw["pages"][0]["panels"][0]["bubbles"][0]["kind"] = kind

    parsed = parse_publication(raw)

    assert parsed.pages[0].panels[0].bubbles[0].kind == kind
