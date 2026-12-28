"""Resolve comic fonts from disk and embed them as base64 ``@font-face`` rules.

Embedding makes exported HTML/PDF/PNG independent of the host's installed fonts: Hindi
(Devanagari) text must never silently fall back to missing-glyph boxes (ADR-0017).
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from packages.core.domain import PublicationDocument
from packages.core.errors import PublicationExportConfigError

_FONT_SUFFIXES: dict[str, tuple[str, str]] = {
    ".woff2": ("font/woff2", "woff2"),
    ".woff": ("font/woff", "woff"),
    ".ttf": ("font/ttf", "truetype"),
    ".otf": ("font/otf", "opentype"),
}
_SUFFIX_PRIORITY = tuple(_FONT_SUFFIXES)
_WEIGHT_REGULAR = "400"
_WEIGHT_BOLD = "700"
_WEIGHT_EXTRABOLD = "800"
_WEIGHT_VARIABLE = "100 900"
# Always embedded when present (never required): Devanagari fallback in the CSS stack.
OPTIONAL_FALLBACK_FAMILIES = ("Noto Sans Devanagari",)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_CSS_UNSAFE = re.compile(r"[^A-Za-z0-9 _-]")
_STEM_SPLIT = re.compile(r"[-_\[ ]")
_SKIPPED_WEIGHTS = re.compile(r"light|thin|medium|black|heavy|semibold|condensed|extra")


class FontNotFoundError(PublicationExportConfigError):
    """A required font family is missing from the configured font directories.

    Deterministic configuration error (not retryable): retrying cannot help.
    """

@dataclass(frozen=True)
class FontFace:
    """One embeddable font file with the CSS descriptors it should be declared under."""

    family: str
    path: Path
    weight: str
    style: str


def _normalize(name: str) -> str:
    return _NON_ALNUM.sub("", name.lower())


def _classify(stem: str) -> tuple[str, str] | None:
    """Return (weight, style) for the faces we embed, or None for the rest (light, thin...)."""
    lowered = stem.lower()
    style = "italic" if "italic" in lowered else "normal"
    if "[" in lowered or "variable" in lowered:
        return _WEIGHT_VARIABLE, style
    if "extrabold" in lowered:
        return _WEIGHT_EXTRABOLD, style
    if "bold" in lowered and "semibold" not in lowered:
        return _WEIGHT_BOLD, style
    if _SKIPPED_WEIGHTS.search(lowered):
        return None
    return _WEIGHT_REGULAR, style


def _base_name(stem: str) -> str:
    return _normalize(_STEM_SPLIT.split(stem, maxsplit=1)[0])


def _candidates(search_dirs: tuple[Path, ...]) -> list[Path]:
    found: list[Path] = []
    for root in search_dirs:
        if root.is_dir():
            found.extend(p for p in root.rglob("*") if p.suffix.lower() in _FONT_SUFFIXES)
    return sorted(found)


def _faces_for_family(family: str, files: list[Path]) -> list[FontFace]:
    target = _normalize(family)
    best: dict[tuple[str, str], FontFace] = {}
    for path in files:
        if _base_name(path.stem) not in (target, f"{target}variable"):
            continue
        descriptors = _classify(path.stem)
        if descriptors is None:
            continue
        current = best.get(descriptors)
        rank = _SUFFIX_PRIORITY.index(path.suffix.lower())
        if current is None or rank < _SUFFIX_PRIORITY.index(current.path.suffix.lower()):
            best[descriptors] = FontFace(family, path, descriptors[0], descriptors[1])
    return list(best.values())


def required_font_families(publication: PublicationDocument) -> tuple[str, ...]:
    """Families the document's typography and bubbles name explicitly (order-stable, unique)."""
    typo = publication.typography
    names = [typo.latin_font, typo.devanagari_font, typo.caption_font]
    for page in publication.pages:
        for panel in page.panels:
            names.extend(b.font_family for b in panel.bubbles)
    return tuple(dict.fromkeys(n for n in names if n))


def resolve_font_faces(
    required: tuple[str, ...], search_dirs: tuple[Path, ...]
) -> tuple[FontFace, ...]:
    """Find font files for ``required`` (error if any family is absent) plus optional fallbacks."""
    files = _candidates(search_dirs)
    faces: list[FontFace] = []
    missing: list[str] = []
    for family in required:
        found = _faces_for_family(family, files)
        faces.extend(found)
        if not found:
            missing.append(family)
    if missing:
        searched = ", ".join(str(d) for d in search_dirs) or "(no font directories configured)"
        raise FontNotFoundError(
            f"Required font famil{'y' if len(missing) == 1 else 'ies'} not found: "
            f"{', '.join(missing)} (searched: {searched})"
        )
    for family in OPTIONAL_FALLBACK_FAMILIES:
        if family not in required:
            faces.extend(_faces_for_family(family, files))
    return tuple(faces)


@lru_cache(maxsize=64)
def _encoded(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def font_face_css(faces: tuple[FontFace, ...]) -> str:
    """Render ``@font-face`` rules with each font file inlined as a data URI."""
    rules = []
    for face in faces:
        mime, fmt = _FONT_SUFFIXES[face.path.suffix.lower()]
        family = _CSS_UNSAFE.sub("", face.family)
        rules.append(
            f"@font-face {{ font-family: '{family}'; font-weight: {face.weight};"
            f" font-style: {face.style}; font-display: block;"
            f" src: url(data:{mime};base64,{_encoded(face.path)}) format('{fmt}'); }}"
        )
    return "\n".join(rules)
