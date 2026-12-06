"""Versioned storyboard-to-pixels contract for deterministic Shorts renders."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

CONTRACT_VERSION = "shorts-render-v1"
FRAME_WIDTH = 1080
FRAME_HEIGHT = 1920
FRAME_RATE = 30
MAX_SCENES = 8
MAX_VISUAL_CHARS = 500
MAX_KEYWORD_CHARS = 120
FONT_PATH = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "DejaVuSans-Bold.ttf"


class RenderContractError(ValueError):
    """Storyboard cannot be mapped deterministically to output frames."""


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RenderContractError(f"scene {field} must be a finite number")
    value = float(value)
    if not math.isfinite(value):
        raise RenderContractError(f"scene {field} must be a finite number")
    return value


def _format_time(frame: int, fps: int = FRAME_RATE) -> str:
    tenths = round(frame * 10 / fps)
    minutes, remainder = divmod(tenths, 600)
    seconds, tenth = divmod(remainder, 10)
    return f"{minutes:02d}:{seconds:02d}.{tenth}"


def build_scene_plan(scene_list: Any, audio_duration_s: float, fps: int = FRAME_RATE) -> dict:
    """Validate a storyboard and turn starts into exact frame intervals.

    ``time_s`` is an inclusive start boundary. The first scene begins at frame
    zero; each later scene replaces the previous one at its rounded frame; the
    final scene ends at the exact frame count derived from probed audio length.
    The renderer never infers order from asset list order or keyword similarity.
    """
    if not isinstance(scene_list, list) or not scene_list:
        raise RenderContractError("scene_list must be a non-empty list")
    if len(scene_list) > MAX_SCENES:
        raise RenderContractError(f"scene_list has {len(scene_list)} scenes (maximum {MAX_SCENES})")
    if isinstance(fps, bool) or not isinstance(fps, int) or fps != FRAME_RATE:
        raise RenderContractError(f"render contract requires exactly {FRAME_RATE} fps")
    duration = _number(audio_duration_s, "audio duration")
    if duration <= 0 or duration > 60:
        raise RenderContractError(f"audio duration must be greater than 0 and at most 60 seconds; got {duration}")

    total_frames = round(duration * fps)
    if total_frames < 1:
        raise RenderContractError("audio is shorter than one output frame")

    normalized: list[dict] = []
    previous_time = None
    previous_frame = None
    for index, item in enumerate(scene_list):
        if not isinstance(item, dict):
            raise RenderContractError(f"scene {index} must be an object")
        start_s = _number(item.get("time_s"), f"{index}.time_s")
        visual = item.get("visual")
        keyword = item.get("search_keyword")
        if not isinstance(visual, str) or not visual.strip():
            raise RenderContractError(f"scene {index}.visual must be non-empty text")
        if len(visual.strip()) > MAX_VISUAL_CHARS:
            raise RenderContractError(f"scene {index}.visual exceeds {MAX_VISUAL_CHARS} characters")
        if not isinstance(keyword, str) or not keyword.strip():
            raise RenderContractError(f"scene {index}.search_keyword must be non-empty text")
        if len(keyword.strip()) > MAX_KEYWORD_CHARS:
            raise RenderContractError(f"scene {index}.search_keyword exceeds {MAX_KEYWORD_CHARS} characters")
        if start_s < 0:
            raise RenderContractError(f"scene {index}.time_s cannot be negative")
        if index == 0 and abs(start_s) > 1e-9:
            raise RenderContractError("the first scene must start at 0 seconds")
        if previous_time is not None and start_s <= previous_time:
            raise RenderContractError("scene time_s values must be strictly increasing")
        if start_s >= duration:
            raise RenderContractError(f"scene {index} starts at or after the audio end")
        start_frame = round(start_s * fps)
        if start_frame >= total_frames:
            raise RenderContractError(f"scene {index} rounds to a frame at or after the audio end")
        if previous_frame is not None and start_frame <= previous_frame:
            raise RenderContractError("adjacent scene starts collapse to the same output frame")
        normalized.append({
            "index": index,
            "start_s": start_s,
            "start_frame": start_frame,
            "visual": visual.strip(),
            "search_keyword": keyword.strip(),
        })
        previous_time, previous_frame = start_s, start_frame

    for index, scene in enumerate(normalized):
        end_frame = normalized[index + 1]["start_frame"] if index + 1 < len(normalized) else total_frames
        if end_frame <= scene["start_frame"]:
            raise RenderContractError(f"scene {index} has no output frames")
        scene["end_frame"] = end_frame
        scene["end_s"] = end_frame / fps
        scene["start_label"] = _format_time(scene["start_frame"], fps)
        scene["end_label"] = _format_time(end_frame, fps)

    payload = {
        "contract_version": CONTRACT_VERSION,
        "width": FRAME_WIDTH,
        "height": FRAME_HEIGHT,
        "fps": fps,
        "audio_duration_s": duration,
        "total_frames": total_frames,
        "scenes": normalized,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    payload["sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def _font(size: int, font_path: str | Path | None = None) -> ImageFont.FreeTypeFont:
    path = Path(font_path) if font_path is not None else FONT_PATH
    if not path.is_file():
        raise FileNotFoundError(f"required renderer font is missing: {path}")
    try:
        return ImageFont.truetype(str(path), size=size)
    except OSError as exc:
        raise RuntimeError(f"required renderer font cannot be loaded: {path}") from exc


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def render_scene_art(
    scene: dict,
    plan: dict,
    output_path: str | Path,
    mode: str = "card",
    font_path: str | Path | None = None,
) -> Path:
    """Create deterministic card or transparent scene banner from storyboard data.

    The card/banner makes ``visual``, ``search_keyword`` and timing observable
    pixels rather than renderer-only metadata. The text is deliberately treated
    as data by Pillow; it is never interpolated into an FFmpeg filter expression.
    """
    if mode not in {"card", "banner"}:
        raise RenderContractError(f"unsupported scene art mode: {mode}")
    font_path = Path(font_path) if font_path is not None else FONT_PATH
    if not font_path.is_file() or font_path.is_symlink():
        raise FileNotFoundError(f"required renderer font is missing or not regular: {font_path}")

    width, height = FRAME_WIDTH, FRAME_HEIGHT
    visual = scene["visual"]
    keyword = scene["search_keyword"]
    digest = hashlib.sha256(
        f"{scene['index']}\0{scene['start_frame']}\0{scene['end_frame']}\0{visual}\0{keyword}".encode("utf-8")
    ).digest()
    palette = ((15, 23, 42), (24, 24, 39), (18, 37, 56), (31, 26, 49), (16, 43, 46))
    base = palette[digest[0] % len(palette)]
    accent = (80 + digest[1] % 120, 130 + digest[2] % 100, 170 + digest[3] % 80)

    if mode == "card":
        image = Image.new("RGB", (width, height), base)
        draw = ImageDraw.Draw(image, "RGBA")
        # A coarse vertical gradient stays deterministic without a per-pixel
        # Python loop over a 1080x1920 canvas.
        for y in range(0, height, 24):
            lift = int(24 * y / (height - 1))
            color = tuple(min(255, c + lift) for c in base)
            draw.rectangle((0, y, width, min(height, y + 24)), fill=(*color, 255))
        # Stable, content-derived geometry supplies a visual mark without any
        # stock-photo, network, model, or random-number fallback.
        cx = 140 + digest[4] * 3
        cy = 260 + digest[5] * 2
        radius = 170 + digest[6]
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=(*accent, 130), width=9)
        draw.line((0, 440 + digest[7], width, 800 + digest[8]), fill=(*accent, 70), width=6)
        draw.rounded_rectangle((74, 500, 1006, 1195), radius=34, fill=(5, 8, 18, 205), outline=(*accent, 220), width=3)
        text_color = (255, 255, 255, 255)
        y_text = 590
        visual_font = _font(66, font_path)
        for line in _wrap(draw, visual, visual_font, 820)[:5]:
            draw.text((130, y_text), line, font=visual_font, fill=text_color, stroke_width=1, stroke_fill=(0, 0, 0, 255))
            y_text += 88
        keyword_font = _font(34, font_path)
        draw.text((130, 1100), f"SCENE SEARCH  ·  {keyword}", font=keyword_font, fill=(*accent, 255))
        meta_font = _font(30, font_path)
        draw.text((78, 78), f"SCENE {scene['index'] + 1:02d}   {scene['start_label']}–{scene['end_label']}", font=meta_font, fill=(220, 230, 245, 255))
    else:
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image, "RGBA")
        draw.rounded_rectangle((58, 72, 1022, 520), radius=30, fill=(3, 7, 18, 200), outline=(*accent, 240), width=4)
        meta_font = _font(30, font_path)
        visual_font = _font(52, font_path)
        keyword_font = _font(27, font_path)
        draw.text((98, 98), f"SCENE {scene['index'] + 1:02d}   {scene['start_label']}–{scene['end_label']}", font=meta_font, fill=(224, 233, 248, 255))
        y_text = 170
        for line in _wrap(draw, visual, visual_font, 840)[:4]:
            draw.text((98, y_text), line, font=visual_font, fill=(255, 255, 255, 255), stroke_width=1, stroke_fill=(0, 0, 0, 255))
            y_text += 66
        draw.text((98, 455), f"SEARCH  ·  {keyword}", font=keyword_font, fill=(*accent, 255))

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    if mode == "banner":
        image.save(output, format="PNG", optimize=False)
    else:
        image.save(output, format="PNG", optimize=False)
    return output
