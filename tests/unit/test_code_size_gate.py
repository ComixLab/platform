"""The size gate enforces AGENTS.md limits and the repository currently satisfies them."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_code_size.py"


@pytest.fixture(scope="module")
def gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_code_size", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_flags_function_over_limit(tmp_path: Path, gate: ModuleType) -> None:
    body = "\n".join(f"    x{i} = {i}" for i in range(gate.MAX_FUNCTION_LINES))
    path = tmp_path / "long_fn.py"
    path.write_text(f"def too_long() -> None:\n{body}\n", encoding="utf-8")
    assert any("too_long()" in msg for msg in gate.violations(path))


def test_flags_file_over_limit(tmp_path: Path, gate: ModuleType) -> None:
    path = tmp_path / "long_file.py"
    path.write_text("\n".join(f"a{i} = {i}" for i in range(gate.MAX_FILE_LINES + 1)) + "\n")
    assert any("lines (max" in msg for msg in gate.violations(path))


def test_accepts_small_module(tmp_path: Path, gate: ModuleType) -> None:
    path = tmp_path / "ok.py"
    path.write_text("def f() -> int:\n    return 1\n", encoding="utf-8")
    assert gate.violations(path) == []


def test_repository_has_no_size_violations(gate: ModuleType) -> None:
    assert gate.main() == 0


def test_discovers_tracked_files_with_spaces_and_non_ascii_names(
    tmp_path: Path, gate: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "apps").mkdir()
    names = ["plain.py", "space name.py", "café.py"]
    for name in names:
        (tmp_path / "apps" / name).write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    found = {p.name for p in gate._tracked_python_files()}
    assert found == set(names)
