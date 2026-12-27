"""Fail when production Python contains copy-pasted blocks (AGENTS.md section 2, DRY).

Slides a window of MIN_DUPLICATE_LINES normalized code lines over every tracked production file
(same scope as check_code_size.py: tests, generated code and Alembic revisions are exempt) and
reports any window that appears in two or more places. Imports, blank lines, comments, brackets
and bare ``name: type`` lines (parameters, dataclass fields, Protocol signatures) are ignored
so declarations that must mirror each other do not count. Extract a shared helper instead of
copying; do not reword lines to dodge the check.
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

from check_code_size import tracked_python_files

MIN_DUPLICATE_LINES = 8
MIN_OCCURRENCES = 2
_NOISE = re.compile(
    r"^(?:#.*|from \S+ import .*|import \S+.*|[\)\]\}\(\[\{,]+|@\w+.*|\"\"\".*|'''.*"
    r"|\w+: [\w\[\], |.\"']+,?|\*,|\w+,|\w+=\w+,|\w+=\w+\.\w+,)$"
)


def _code_lines(path: Path) -> list[tuple[int, str]]:
    """Return (line number, normalized text) for lines that carry logic."""
    kept: list[tuple[int, str]] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = " ".join(raw.split())
        if text and not _NOISE.match(text):
            kept.append((number, text))
    return kept


def find_duplicates(paths: list[Path]) -> list[str]:
    """Map every window of normalized lines to its locations; report windows seen twice."""
    seen: dict[tuple[str, ...], list[tuple[Path, int]]] = defaultdict(list)
    for path in paths:
        lines = _code_lines(path)
        for start in range(len(lines) - MIN_DUPLICATE_LINES + 1):
            window = tuple(text for _, text in lines[start : start + MIN_DUPLICATE_LINES])
            seen[window].append((path, lines[start][0]))
    by_files: dict[tuple[Path, ...], str] = {}
    for places in seen.values():
        if len(places) >= MIN_OCCURRENCES:
            files = tuple(sorted({p for p, _ in places}))
            where = ", ".join(f"{p}:{n}" for p, n in sorted(places))
            by_files.setdefault(files, f"duplicated {MIN_DUPLICATE_LINES}+ line block at {where}")
    return sorted(by_files.values())


def main() -> int:
    problems = find_duplicates(tracked_python_files())
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(
            f"{len(problems)} duplicated block(s): extract a shared helper (DRY).", file=sys.stderr
        )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
