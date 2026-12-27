"""The duplicate-code gate flags copy-pasted blocks and the repository currently passes it."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture(scope="module")
def gate() -> ModuleType:
    sys.path.insert(0, str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "check_duplicates", _SCRIPTS / "check_duplicates.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _block(prefix: str, count: int) -> str:
    return "\n".join(f"    value_{i} = compute({i}) + {prefix}" for i in range(count)) + "\n"


def test_flags_block_copied_between_files(tmp_path: Path, gate: ModuleType) -> None:
    shared = _block("x", gate.MIN_DUPLICATE_LINES)
    first, second = tmp_path / "a.py", tmp_path / "b.py"
    first.write_text(f"def one() -> None:\n{shared}")
    second.write_text(f"def two() -> None:\n{shared}")
    problems = gate.find_duplicates([first, second])
    assert len(problems) == 1 and "a.py" in problems[0] and "b.py" in problems[0]


def test_ignores_short_overlap_imports_and_declarations(tmp_path: Path, gate: ModuleType) -> None:
    decl = "from pkg import (\n" + "".join(f"    name_{i},\n" for i in range(12)) + ")\n"
    fields = "".join(f"    field_{i}: int\n" for i in range(12))
    first, second = tmp_path / "a.py", tmp_path / "b.py"
    first.write_text(decl + "class A:\n" + fields + _block("a", gate.MIN_DUPLICATE_LINES - 1))
    second.write_text(decl + "class B:\n" + fields + _block("a", gate.MIN_DUPLICATE_LINES - 1))
    assert gate.find_duplicates([first, second]) == []


def test_repository_has_no_duplicated_blocks(gate: ModuleType) -> None:
    assert gate.main() == 0
