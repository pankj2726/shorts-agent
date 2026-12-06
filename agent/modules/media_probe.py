"""Small ffprobe wrapper used for declared-input and independent-output checks."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any


class MediaProbeError(RuntimeError):
    """ffprobe is missing, failed, or returned malformed media metadata."""


PROBE_ENTRIES = (
    "format=duration,format_name,size,bit_rate:"
    "stream=index,codec_type,codec_name,width,height,pix_fmt,"
    "r_frame_rate,avg_frame_rate,duration,nb_frames,sample_rate,channels,channel_layout"
)


def probe(path: str | Path, timeout_s: int = 30) -> dict[str, Any]:
    """Independently inspect encoded streams and container metadata."""
    source = Path(path)
    if not source.is_file() or source.is_symlink():
        raise MediaProbeError(f"media file is missing, not regular, or a symlink: {source}")
    executable = shutil.which("ffprobe")
    if not executable:
        raise MediaProbeError("ffprobe is required but was not found on PATH")
    cmd = [
        executable, "-v", "error", "-print_format", "json",
        "-show_entries", PROBE_ENTRIES, "-show_streams", "-show_format", str(source),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MediaProbeError(f"ffprobe could not inspect {source.name}: {type(exc).__name__}") from exc
    if result.returncode != 0:
        raise MediaProbeError(
            f"ffprobe rejected {source.name} (exit {result.returncode}): {result.stderr[-1200:].strip()}"
        )
    try:
        info = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaProbeError(f"ffprobe returned malformed JSON for {source.name}") from exc
    if not isinstance(info, dict) or not isinstance(info.get("streams"), list):
        raise MediaProbeError(f"ffprobe response for {source.name} has no stream list")
    if not isinstance(info.get("format"), dict):
        raise MediaProbeError(f"ffprobe response for {source.name} has no format metadata")
    return info


def duration_seconds(info: dict[str, Any], stream_type: str | None = None) -> float:
    """Get a finite positive stream or container duration, otherwise fail."""
    streams = info.get("streams", [])
    if stream_type:
        candidates = [s for s in streams if s.get("codec_type") == stream_type]
        if not candidates:
            raise MediaProbeError(f"no {stream_type} stream found")
        raw = candidates[0].get("duration")
        if raw in (None, "N/A"):
            raw = info.get("format", {}).get("duration")
    else:
        raw = info.get("format", {}).get("duration")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise MediaProbeError(f"duration is missing or malformed: {raw!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise MediaProbeError(f"duration is not finite and positive: {value!r}")
    return value


def parse_frame_rate(value: Any) -> float | None:
    """Parse ffprobe's rational frame-rate representation."""
    if not isinstance(value, str) or "/" not in value:
        return None
    numerator, denominator = value.split("/", 1)
    try:
        num = float(numerator)
        den = float(denominator)
    except ValueError:
        return None
    if not math.isfinite(num) or not math.isfinite(den) or den == 0:
        return None
    return num / den
