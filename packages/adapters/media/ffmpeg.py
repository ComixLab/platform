"""FFmpeg/FFprobe adapter implementing MediaProcessorPort."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from packages.core.domain import MediaNormalizeOutput, MediaProbe
from packages.core.errors import MediaInputError, MediaProcessingError


def _parse_fps(raw_rate: Any) -> float:
    """Parse an ffprobe rational frame-rate string such as '30000/1001'."""
    if not isinstance(raw_rate, str) or not raw_rate:
        return 0.0
    if "/" in raw_rate:
        num_str, den_str = raw_rate.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
        except ValueError:
            return 0.0
        return num / den if den != 0 else 0.0
    try:
        return float(raw_rate)
    except ValueError:
        return 0.0


def _parse_rotation(stream: dict[str, Any]) -> int:
    """Extract display rotation degrees from video stream side data or tags."""
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list):
        for entry in side_data:
            if isinstance(entry, dict) and "rotation" in entry:
                try:
                    return int(float(entry["rotation"]))
                except (TypeError, ValueError):
                    pass
    tags = stream.get("tags")
    if isinstance(tags, dict) and "rotate" in tags:
        try:
            return int(float(tags["rotate"]))
        except (TypeError, ValueError):
            pass
    return 0


def _parse_duration_ms(fmt: dict[str, Any], video_stream: dict[str, Any] | None) -> int:
    """Extract duration in milliseconds from container format or video stream."""
    raw_duration = fmt.get("duration")
    if raw_duration is None and video_stream is not None:
        raw_duration = video_stream.get("duration")
    if raw_duration is None:
        return 0
    try:
        return max(0, round(float(raw_duration) * 1000))
    except (TypeError, ValueError):
        return 0


def parse_ffprobe_json(raw_json: str) -> MediaProbe:
    """Parse raw ffprobe JSON output into a MediaProbe domain object."""
    try:
        data = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise MediaProcessingError(f"Invalid ffprobe JSON output: {exc}") from exc

    if not isinstance(data, dict):
        raise MediaProcessingError("ffprobe JSON output must be an object")

    fmt_raw = data.get("format")
    fmt: dict[str, Any] = fmt_raw if isinstance(fmt_raw, dict) else {}
    streams_raw = data.get("streams")
    streams: list[dict[str, Any]] = (
        [s for s in streams_raw if isinstance(s, dict)] if isinstance(streams_raw, list) else []
    )

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    codec_raw = video_stream.get("codec_name") if video_stream else None
    video_codec = str(codec_raw) if codec_raw is not None else None
    width = int(video_stream.get("width", 0)) if video_stream else 0
    height = int(video_stream.get("height", 0)) if video_stream else 0
    fps = _parse_fps(video_stream.get("r_frame_rate")) if video_stream else 0.0
    rotation_deg = _parse_rotation(video_stream) if video_stream else 0
    duration_ms = _parse_duration_ms(fmt, video_stream)

    return MediaProbe(
        format_name=str(fmt.get("format_name", "")),
        video_codec=video_codec,
        width=width,
        height=height,
        duration_ms=duration_ms,
        fps=fps,
        has_audio=has_audio,
        rotation_deg=rotation_deg,
    )


# Landscape is bounded to 1920x1080 and portrait to 1080x1920 so vertical video is not shrunk
# into a landscape box; the second scale forces even dimensions for yuv420p.
_NORMALIZE_VIDEO_FILTER = (
    "scale=w='if(gte(iw,ih),min(1920,iw),min(1080,iw))':"
    "h='if(gte(iw,ih),min(1080,ih),min(1920,ih))':"
    "force_original_aspect_ratio=decrease,"
    "scale=trunc(iw/2)*2:trunc(ih/2)*2"
)
_X264_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]


def build_normalize_video_cmd(
    src_path: Path,
    video_out: Path,
    *,
    target_fps: int = 30,
) -> list[str]:
    """Build the ffmpeg command to normalize video to CFR H.264 yuv420p (no audio, no metadata)."""
    return [
        "ffmpeg",
        "-y",
        *("-protocol_whitelist", "file,pipe"),
        *("-i", str(src_path)),
        *("-map_metadata", "-1"),
        "-an",
        *("-vf", _NORMALIZE_VIDEO_FILTER),
        *("-r", str(target_fps)),
        *("-fps_mode", "cfr"),
        *_X264_ARGS,
        *("-movflags", "+faststart"),
        str(video_out),
    ]


def build_normalize_audio_cmd(src_path: Path, audio_out: Path) -> list[str]:
    """Build the ffmpeg command to extract mono 16kHz PCM WAV audio."""
    return [
        "ffmpeg",
        "-y",
        "-protocol_whitelist",
        "file,pipe",
        "-i",
        str(src_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(audio_out),
    ]


def build_silent_audio_cmd(audio_out: Path, *, duration_ms: int) -> list[str]:
    """Build the ffmpeg command to synthesize a silent mono 16kHz PCM WAV."""
    duration_s = max(duration_ms / 1000.0, 0.1)
    return [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=16000:cl=mono",
        "-t",
        f"{duration_s:.3f}",
        "-c:a",
        "pcm_s16le",
        str(audio_out),
    ]


# FFmpeg parses untrusted media; never hand it DB/R2/Key Vault secrets via environ.
_SAFE_ENV = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}


class FFmpegMediaAdapter:
    """MediaProcessorPort implementation backed by local ffmpeg/ffprobe binaries."""

    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        probe_timeout_s: float = 30.0,
        normalize_timeout_s: float = 300.0,
    ) -> None:
        self._ffmpeg_bin = ffmpeg_bin
        self._ffprobe_bin = ffprobe_bin
        self._probe_timeout_s = probe_timeout_s
        self._normalize_timeout_s = normalize_timeout_s

    def _run(self, cmd: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
        try:
            proc = subprocess.run(
                cmd,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                env=_SAFE_ENV,
            )
        except FileNotFoundError as exc:
            raise MediaProcessingError(f"Media binary not found: {cmd[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise MediaProcessingError(f"Media command timed out after {timeout}s") from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise MediaInputError(
                f"Media command failed with exit code {proc.returncode}: {detail}"
            )
        return proc

    def probe(self, src_path: Path) -> MediaProbe:
        cmd = [
            self._ffprobe_bin,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(src_path),
        ]
        proc = self._run(cmd, timeout=self._probe_timeout_s)
        return parse_ffprobe_json(proc.stdout)

    def normalize(
        self,
        src_path: Path,
        video_out: Path,
        audio_out: Path,
        *,
        target_fps: int = 30,
    ) -> MediaNormalizeOutput:
        probe = self.probe(src_path)

        video_cmd = build_normalize_video_cmd(src_path, video_out, target_fps=target_fps)
        video_cmd[0] = self._ffmpeg_bin
        self._run(video_cmd, timeout=self._normalize_timeout_s)

        if probe.has_audio:
            audio_cmd = build_normalize_audio_cmd(src_path, audio_out)
        else:
            audio_cmd = build_silent_audio_cmd(audio_out, duration_ms=probe.duration_ms)
        audio_cmd[0] = self._ffmpeg_bin
        self._run(audio_cmd, timeout=self._normalize_timeout_s)

        return MediaNormalizeOutput(
            video_bytes=video_out.stat().st_size,
            audio_bytes=audio_out.stat().st_size,
            normalized_fps=target_fps,
        )
