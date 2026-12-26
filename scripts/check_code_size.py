"""Fail when production Python exceeds AGENTS.md size limits (files <=300, functions <=40 lines).

Complexity (<=10) is enforced separately by ruff C901. Tests, generated code and Alembic
revision scripts are exempt: tests are long by nature of arrange/act/assert, and revisions are
declarative DDL.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

MAX_FILE_LINES = 300
MAX_FUNCTION_LINES = 40
ROOTS = ("apps", "packages", "scripts")
EXEMPT_PARTS = ("/generated/", "/migrations/versions/", "/tests/")


def _tracked_python_files() -> list[Path]:
    out = subprocess.run(
        [
            "git",
            "ls-files",
            "-z",
            *(f"{root}/**/*.py" for root in ROOTS),
            *(f"{r}/*.py" for r in ROOTS),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\0")
    return sorted(
        {
            Path(p)
            for p in out
            if p and Path(p).exists() and not any(part in f"/{p}" for part in EXEMPT_PARTS)
        }
    )


def violations(path: Path) -> list[str]:
    """Return human-readable size violations for one file."""
    source = path.read_text(encoding="utf-8")
    found: list[str] = []
    line_count = len(source.splitlines())
    if line_count > MAX_FILE_LINES:
        found.append(f"{path}: {line_count} lines (max {MAX_FILE_LINES}); split by responsibility")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > MAX_FUNCTION_LINES:
                found.append(
                    f"{path}:{node.lineno}: {node.name}() is {length} lines "
                    f"(max {MAX_FUNCTION_LINES}); extract helpers"
                )
    return found


def main() -> int:
    problems = [msg for path in _tracked_python_files() for msg in violations(path)]
    for msg in problems:
        print(msg)
    if problems:
        print(f"\n{len(problems)} size violation(s). See AGENTS.md section 2.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
