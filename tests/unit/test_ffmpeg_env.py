"""FFmpeg subprocesses must not inherit application secrets."""

from __future__ import annotations

import subprocess

import pytest

from packages.adapters.media.ffmpeg import FFmpegMediaAdapter


def test_ffmpeg_runs_with_path_only_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMIXLAB_DATABASE_URL", "postgresql://secret")
    seen: dict[str, object] = {}

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["env"] = kwargs.get("env")
        return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    FFmpegMediaAdapter()._run(["ffprobe", "-version"], timeout=5)
    env = seen["env"]
    assert isinstance(env, dict) and set(env) == {"PATH"}
