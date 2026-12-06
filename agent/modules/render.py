"""Deterministic video assembly with a versioned storyboard-to-pixels contract.

Contract v1: every scene boundary is quantized to a 30-fps frame; ``visual``
and ``search_keyword`` are painted into a deterministic scene card/banner;
missing media, fonts, captions, audio, FFmpeg, or rights evidence is fatal. The
encoded MP4 is then independently inspected by qa.py with ffprobe and decoded
caption-frame pixel checks.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import stat
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from agent.modules import captions, media_probe, rights
from agent.modules.notify import notify
from agent.modules.render_contract import (
    CONTRACT_VERSION,
    FONT_PATH,
    FRAME_HEIGHT,
    FRAME_RATE,
    FRAME_WIDTH,
    RenderContractError,
    build_scene_plan,
    render_scene_art,
)

logger = logging.getLogger(__name__)
TARGET_W, TARGET_H = FRAME_WIDTH, FRAME_HEIGHT
TARGET_FPS = FRAME_RATE
TARGET_LUFS = -14.0


class RenderError(RuntimeError):
    """A required render input, asset, or renderer operation failed."""


def render_short(
    video_id: int,
    script_data: dict,
    tts_data: dict,
    clips: list[dict],
    music: Optional[dict],
    output_dir: Path,
) -> dict:
    """Render one MP4 using private snapshots of every local render input.

    Rights are checked against the snapshot bytes, not merely the original
    pathnames. FFmpeg, Pillow, and caption parsing all consume those same
    snapshots, so replacing a source path after rights verification cannot
    change the render inputs.
    """
    if isinstance(video_id, bool) or not isinstance(video_id, int) or video_id < 1:
        raise RenderError("video_id must be a positive integer")
    if not isinstance(script_data, dict) or not isinstance(tts_data, dict):
        raise RenderError("script_data and tts_data must be objects")
    if clips is None or not isinstance(clips, list):
        raise RenderError("clips must be a list; use [] only for the explicit scene-card profile")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"video_{video_id}_final.mp4"
    tmp_root = Path(tempfile.mkdtemp(prefix=f".shorts-render-{video_id}-", dir=output_dir))
    try:
        audio_path, audio_sha256 = _snapshot_file(tts_data.get("audio_path"), tmp_root, "audio")
        caption_path, captions_sha256 = _snapshot_file(tts_data.get("vtt_path"), tmp_root, "captions")
        font_dir = tmp_root / "fonts"
        font_dir.mkdir(mode=0o700)
        font_path, font_sha256 = _snapshot_file(FONT_PATH, font_dir, "font")
        try:
            captions_text = caption_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise RenderError(f"render: caption snapshot is not readable: {type(exc).__name__}") from exc

        try:
            audio_info = media_probe.probe(audio_path)
            audio_duration_s = media_probe.duration_seconds(audio_info, "audio")
        except media_probe.MediaProbeError as exc:
            raise RenderError(f"render: cannot verify voiceover audio: {exc}") from exc
        declared_duration = tts_data.get("duration_s")
        if declared_duration not in (None, 0, 0.0, ""):
            try:
                declared = float(declared_duration)
            except (TypeError, ValueError):
                raise RenderError(f"render: declared audio duration is malformed: {declared_duration!r}") from None
            if not math.isfinite(declared) or abs(declared - audio_duration_s) > max(0.75, audio_duration_s * 0.03):
                raise RenderError(
                    "render: supplied audio duration disagrees with ffprobe "
                    f"({declared_duration!r}s declared, {audio_duration_s:.3f}s encoded)"
                )

        try:
            plan = build_scene_plan(script_data.get("scene_list"), audio_duration_s)
        except RenderContractError as exc:
            raise RenderError(f"render contract: {exc}") from exc

        caption_check = captions.validate_captions_text(
            captions_text, audio_duration_s, require_sync=True,
        )
        if not caption_check["passed"]:
            raise RenderError(f"render: WebVTT validation failed: {caption_check['reason']}")

        render_mode = script_data.get("render_mode", "cards")
        if render_mode not in {"cards", "stock"}:
            raise RenderError(f"render: unsupported explicit render_mode {render_mode!r}")
        if render_mode == "cards" and clips:
            raise RenderError("render: scene-card mode does not accept stock clip inputs")
        if render_mode == "stock" and not clips:
            raise RenderError("render: stock mode requested but no clips were selected; refusing card substitution")

        source_scene_assets = _map_scene_assets(plan["scenes"], clips)
        scene_assets: list[dict | None] = []
        scene_asset_hashes: list[dict | None] = []
        scene_asset_dir = tmp_root / "scene-assets"
        scene_asset_dir.mkdir(mode=0o700)
        dependencies: list[dict] = [
            {"path": audio_path, "asset_type": "voice"},
            {"path": font_path, "asset_type": "font"},
        ]
        for index, scene_asset in enumerate(source_scene_assets):
            if scene_asset is None:
                scene_assets.append(None)
                scene_asset_hashes.append(None)
                continue
            snapshot_path, digest = _snapshot_file(scene_asset["path"], scene_asset_dir, f"asset_{index:02d}")
            snapshot_asset = {
                "path": snapshot_path,
                "asset_type": scene_asset["asset_type"],
                "sha256": digest,
            }
            scene_assets.append(snapshot_asset)
            scene_asset_hashes.append({"asset_type": scene_asset["asset_type"], "sha256": digest})
            dependencies.append({"path": snapshot_path, "asset_type": scene_asset["asset_type"]})

        music_input = None
        music_sha256 = None
        if music is not None:
            if not isinstance(music, dict):
                raise RenderError("music must be null or an asset object")
            music_source = _required_path(music.get("local_path"), "requested music")
            music_path, music_sha256 = _snapshot_file(music_source, tmp_root, "music")
            music_input = {**music, "local_path": str(music_path), "asset_type": "audio"}
            dependencies.append({"path": music_path, "asset_type": "audio"})

        try:
            rights_snapshot = rights.check_assets(dependencies, action="render")
        except rights.RightsError as exc:
            raise RenderError(f"render blocked by rights enforcement: {exc}") from exc

        notify("RENDER_START", f"Assembling video_id={video_id}", level="info")
        pending_output = tmp_root / f"video_{video_id}_final.pending.mp4"
        segment_paths: list[Path] = []
        for scene, scene_asset in zip(plan["scenes"], scene_assets, strict=True):
            art_path = tmp_root / f"scene_{scene['index']:02d}.png"
            art_mode = "banner" if scene_asset is not None else "card"
            render_scene_art(scene, plan, art_path, mode=art_mode, font_path=font_path)
            segment_path = tmp_root / f"segment_{scene['index']:02d}.mp4"
            frame_count = scene["end_frame"] - scene["start_frame"]
            _render_scene_segment(scene_asset, art_path, segment_path, frame_count)
            segment_paths.append(segment_path)

        uncaptioned_path = tmp_root / "assembled.mp4"
        _assemble_timeline(
            segment_paths=segment_paths,
            audio_path=audio_path,
            music=music_input,
            frame_count=plan["total_frames"],
            duration_s=audio_duration_s,
            output=uncaptioned_path,
        )
        _burn_or_export(
            uncaptioned_path,
            str(caption_path),
            pending_output,
            duration_s=audio_duration_s,
            video_id=video_id,
            font_path=font_path,
        )
        # Basic container check before the atomic rename. qa.check_render repeats
        # and expands this probe independently after render_short returns.
        try:
            final_probe = media_probe.probe(pending_output)
            media_probe.duration_seconds(final_probe, "video")
            media_probe.duration_seconds(final_probe, "audio")
        except media_probe.MediaProbeError as exc:
            raise RenderError(f"render produced an invalid MP4: {exc}") from exc
        if pending_output.stat().st_size <= 0:
            raise RenderError("render produced an empty MP4")
        os.replace(pending_output, out_path)

        render_info = {
            "video_path": str(out_path),
            "audio_sha256": audio_sha256,
            "captions_sha256": captions_sha256,
            # QA receives the exact immutable text consumed by the ASS renderer;
            # it never reopens the mutable source VTT pathname.
            "captions_text": captions_text,
            "font_sha256": font_sha256,
            "render_inputs": {
                "audio_sha256": audio_sha256,
                "font_sha256": font_sha256,
                "scene_assets": scene_asset_hashes,
                "music_sha256": music_sha256,
                "captions_sha256": captions_sha256,
            },
            "render_contract_version": CONTRACT_VERSION,
            "scene_plan": plan,
            "scene_plan_sha256": plan["sha256"],
            "scene_mode": "stock-with-storyboard-banner" if render_mode == "stock" else "deterministic-scene-cards",
            "rights_snapshot": rights_snapshot,
            "rights_snapshot_sha256": rights.canonical_json_sha256(rights_snapshot),
            "caption_sync_checked": True,
            "source_audio_duration_s": audio_duration_s,
        }
        logger.info(
            "render: done: %s (%d frames at %d fps; %.3fs source audio)",
            out_path, plan["total_frames"], TARGET_FPS, audio_duration_s,
        )
        notify(
            "RENDER_DONE",
            f"Rendered video_id={video_id}; QA must independently verify encoded MP4 and visible captions.",
            level="action",
            video_path=str(out_path),
        )
        return render_info
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _required_path(value, label: str) -> Path:
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise RenderError(f"render: required {label} path is missing")
    path = Path(value)
    if path.is_symlink() or not path.is_file():
        raise RenderError(f"render: required {label} file is missing, not regular, or a symlink: {path}")
    return path.resolve(strict=True)


def _snapshot_file(value, snapshot_dir: Path, label: str) -> tuple[Path, str]:
    """Copy/hash one regular source into the private render directory.

    The digest is computed while copying from a single opened file descriptor;
    all subsequent probes/renderers receive only the private copy. O_NOFOLLOW
    and fstat make the final-component check robust to path replacement.
    """
    source_path = _required_path(value, label)
    suffix = source_path.suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
        suffix = ".bin"
    snapshot_path = snapshot_dir / f"{label}{suffix}"
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    source_fd = None
    try:
        source_fd = os.open(source_path, flags)
        with os.fdopen(source_fd, "rb") as source:
            source_fd = None
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise RenderError(f"render: {label} changed to a non-regular file before snapshot")
            digest = hashlib.sha256()
            with snapshot_path.open("xb") as target:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    target.write(chunk)
                    digest.update(chunk)
                target.flush()
        if snapshot_path.stat().st_size <= 0:
            raise RenderError(f"render: {label} snapshot is empty")
        return snapshot_path, digest.hexdigest()
    except Exception as exc:
        if source_fd is not None:
            try:
                os.close(source_fd)
            except OSError:
                pass
        snapshot_path.unlink(missing_ok=True)
        if isinstance(exc, RenderError):
            raise
        raise RenderError(f"render: could not snapshot {label} ({type(exc).__name__})") from exc


def _asset_type(asset: dict, path: Path) -> str:
    declared = asset.get("asset_type")
    if declared in {"image", "video", "audio", "voice", "font", "other"}:
        return declared
    if declared in {"clip", "generated_image_motion"}:
        return "image" if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"} else "video"
    if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
        return "image"
    if path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".avi"}:
        return "video"
    raise RenderError(f"render: cannot determine media type for {path.name}")


def _map_scene_assets(scenes: list[dict], clips: list[dict]) -> list[dict | None]:
    if not clips:
        return [None] * len(scenes)
    if len(clips) != len(scenes):
        raise RenderError(
            f"render: {len(clips)} clip asset(s) were supplied for {len(scenes)} scenes; "
            "provide a complete one-to-one mapping or explicitly use clips=[] scene-card mode"
        )
    by_index: dict[int, dict] = {}
    for clip in clips:
        if not isinstance(clip, dict):
            raise RenderError("render: every clip must be an asset object")
        index = clip.get("scene_index")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= len(scenes):
            raise RenderError("render: every clip must carry a valid scene_index")
        if index in by_index:
            raise RenderError(f"render: duplicate clip assignment for scene {index}")
        path = _required_path(clip.get("local_path"), f"scene {index} media")
        if clip.get("keyword") and clip["keyword"].strip().casefold() != scenes[index]["search_keyword"].casefold():
            raise RenderError(f"render: clip keyword does not match scene {index} search_keyword")
        by_index[index] = {
            "path": path,
            "asset_type": _asset_type(clip, path),
        }
    if set(by_index) != set(range(len(scenes))):
        raise RenderError("render: scene-media mapping is incomplete")
    return [by_index[index] for index in range(len(scenes))]


def _render_scene_segment(asset: dict | None, art_path: Path, output: Path, frames: int) -> None:
    if frames < 1:
        raise RenderError("render: scene interval has no output frames")
    if asset is None:
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-loop", "1", "-framerate", str(TARGET_FPS), "-i", str(art_path),
            "-frames:v", str(frames), "-vf", "format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-threads", "1", "-r", str(TARGET_FPS), "-fps_mode", "cfr",
            "-map_metadata", "-1", "-metadata", "creation_time=1970-01-01T00:00:00Z",
            "-movflags", "+faststart", str(output),
        ]
        _run_ffmpeg(cmd)
        return

    path = asset["path"]
    if asset["asset_type"] == "image":
        # Decode once here so malformed/stale image assets cannot be silently
        # replaced by a card or a neighboring scene.
        try:
            from PIL import Image
            with Image.open(path) as im:
                im.verify()
        except Exception as exc:
            raise RenderError(f"render: malformed scene image {path}: {type(exc).__name__}") from exc
        input_args = ["-loop", "1", "-framerate", str(TARGET_FPS), "-i", str(path)]
    elif asset["asset_type"] == "video":
        input_args = ["-stream_loop", "-1", "-i", str(path)]
    else:
        raise RenderError(f"render: unsupported scene media type {asset['asset_type']!r}")

    filter_graph = (
        f"[0:v:0]scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_W}:{TARGET_H},setsar=1,fps={TARGET_FPS}[base];"
        f"[1:v:0]format=rgba[overlay];"
        "[base][overlay]overlay=0:0:shortest=1,format=yuv420p[outv]"
    )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        *input_args,
        "-loop", "1", "-framerate", str(TARGET_FPS), "-i", str(art_path),
        "-filter_complex", filter_graph, "-map", "[outv]",
        "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "22", "-threads", "1", "-r", str(TARGET_FPS), "-fps_mode", "cfr",
        "-map_metadata", "-1", "-metadata", "creation_time=1970-01-01T00:00:00Z",
        "-movflags", "+faststart", str(output),
    ]
    _run_ffmpeg(cmd)


def _assemble_timeline(
    segment_paths: list[Path],
    audio_path: Path,
    music: Optional[dict],
    frame_count: int,
    duration_s: float,
    output: Path,
) -> None:
    if not segment_paths:
        raise RenderError("render: no scene segments were generated")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for path in segment_paths:
        cmd.extend(["-i", str(path)])
    audio_index = len(segment_paths)
    cmd.extend(["-i", str(audio_path)])
    music_index = None
    if music is not None:
        music_path = _required_path(music.get("local_path"), "requested music")
        music_index = audio_index + 1
        cmd.extend(["-stream_loop", "-1", "-i", str(music_path)])

    graph_parts = []
    video_inputs = "".join(f"[{i}:v:0]" for i in range(len(segment_paths)))
    graph_parts.append(f"{video_inputs}concat=n={len(segment_paths)}:v=1:a=0[scenev]")
    if music_index is None:
        graph_parts.append(
            f"[{audio_index}:a:0]aresample=48000,"
            f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11[aout]"
        )
    else:
        graph_parts.append(
            f"[{music_index}:a:0]aresample=48000,volume=0.08[bg];"
            f"[{audio_index}:a:0]aresample=48000[voice];"
            "[voice][bg]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix];"
            f"[mix]loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11[aout]"
        )
    cmd.extend([
        "-filter_complex", ";".join(graph_parts),
        "-map", "[scenev]", "-map", "[aout]",
        "-frames:v", str(frame_count), "-t", f"{duration_s:.6f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-threads", "1", "-r", str(TARGET_FPS), "-fps_mode", "cfr", "-g", str(TARGET_FPS * 2),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-map_metadata", "-1", "-metadata", "creation_time=1970-01-01T00:00:00Z",
        "-movflags", "+faststart", str(output),
    ])
    _run_ffmpeg(cmd)


def _burn_or_export(
    normalized: Path,
    vtt_path: Optional[str],
    out_path: Path,
    duration_s: Optional[float],
    video_id: int | str,
    font_path: str | Path | None = None,
) -> None:
    """Validate synchronized VTT and burn it; no caption-less copy-through."""
    if not vtt_path:
        raise RenderError("render: WebVTT captions are required; refusing a caption-less MP4")
    caption_path = Path(vtt_path)
    if caption_path.is_symlink() or not caption_path.is_file():
        raise RenderError(f"render: caption file was requested but does not exist, is not regular, or is a symlink: {caption_path}")
    if duration_s is None or isinstance(duration_s, bool):
        raise RenderError("render: audio duration is unknown; caption synchronization cannot be verified")
    try:
        duration = float(duration_s)
    except (TypeError, ValueError):
        raise RenderError(f"render: audio duration is malformed: {duration_s!r}") from None
    if not math.isfinite(duration) or duration <= 0:
        raise RenderError("render: audio duration must be finite and positive")
    check = captions.validate_captions(caption_path, duration, require_sync=True)
    if not check["passed"]:
        raise RenderError(
            f"render: caption validation failed, refusing to burn subtitles into video_id={video_id}: "
            f"{check['reason']}"
        )
    _ffmpeg_burn_captions(normalized, str(caption_path), out_path, font_path=font_path)


def _escape_filter_path(path: Path) -> str:
    """Escape a literal path for FFmpeg's subtitles filter option grammar."""
    value = path.resolve().as_posix()
    # FFmpeg filter options use backslash escapes; quote protects commas and
    # apostrophes while argv prevents shell interpretation.
    value = value.replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'").replace(",", r"\,")
    return value


def _ffmpeg_burn_captions(
    video: Path,
    vtt_path: str,
    out: Path,
    font_path: str | Path | None = None,
) -> None:
    """Convert validated VTT to ASS and burn visible glyphs with a pinned font."""
    subtitle_path = Path(vtt_path)
    font_path = Path(font_path) if font_path is not None else FONT_PATH
    # Keep renderer intermediates beside the temporary MP4, not beside the
    # caller's source VTT.
    ass_path = video.with_name(f"{video.stem}.captions.ass")
    try:
        captions.vtt_to_ass(subtitle_path, ass_path)
    except Exception as exc:
        raise RenderError(f"render: cannot convert WebVTT to ASS: {exc}") from exc
    if not ass_path.is_file() or not font_path.is_file() or font_path.is_symlink():
        raise RenderError("render: required ASS captions or pinned font snapshot is missing")
    filter_path = _escape_filter_path(ass_path)
    filter_fonts = _escape_filter_path(font_path.parent)
    filter_arg = f"subtitles=filename='{filter_path}':fontsdir='{filter_fonts}'"
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
        "-vf", filter_arg,
        "-map", "0:v:0", "-map", "0:a:0",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-threads", "1", "-r", str(TARGET_FPS), "-fps_mode", "cfr",
        "-c:a", "copy", "-map_metadata", "-1",
        "-metadata", "creation_time=1970-01-01T00:00:00Z", "-movflags", "+faststart", str(out),
    ]
    _run_ffmpeg(cmd)


def _run_ffmpeg(cmd: list[str], timeout_s: int = 300) -> None:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RenderError("ffmpeg is required but was not found on PATH")
    if not cmd or cmd[0] != "ffmpeg":
        raise RenderError("internal renderer command did not use the configured ffmpeg executable")
    actual = [executable, *cmd[1:]]
    logger.debug("render: %s", " ".join(shlex.quote(part) for part in actual))
    try:
        result = subprocess.run(actual, capture_output=True, text=True, timeout=timeout_s, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RenderError(f"ffmpeg invocation failed: {type(exc).__name__}") from exc
    if result.returncode != 0:
        raise RenderError(f"ffmpeg failed (exit {result.returncode}):\n{result.stderr[-3000:]}")
