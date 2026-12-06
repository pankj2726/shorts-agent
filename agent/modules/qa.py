"""Script and rendered-output QA gates.

Rendered-file metadata is always sourced from ffprobe. Caller-supplied width,
duration, caption booleans, or legacy ``assets.license`` text are not evidence.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from agent.modules import captions, media_probe, rights

logger = logging.getLogger(__name__)
CONFIG_DIR = Path(__file__).parent.parent / "config"
QA_REPORT_VERSION = "shorts-render-qa-v2"


def _load_banned() -> list[str]:
    path = CONFIG_DIR / "banned_topics.md"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8").lower()
    return [item.strip().lower() for item in re.findall(r"^- (.+)$", text, re.MULTILINE)]


BANNED_PATTERNS = None


def _get_banned() -> list[str]:
    global BANNED_PATTERNS
    if BANNED_PATTERNS is None:
        BANNED_PATTERNS = _load_banned()
    return BANNED_PATTERNS


def check_script(script: dict) -> dict:
    """QA Gate #1: validate a script dict from the Scriptwriter."""
    errors = []
    hook = script.get("hook", "")
    word_count = len(hook.split())
    if word_count > 12:
        errors.append(f"Hook is {word_count} words (max 12): '{hook}'")
    if not hook.strip():
        errors.append("Hook is empty")

    duration = script.get("estimated_duration_s", 0)
    if not (20 <= duration <= 45):
        errors.append(f"Estimated duration {duration}s is outside 20–45s range")

    title = script.get("title", "")
    if len(title) > 60:
        errors.append(f"Title is {len(title)} chars (max 60)")
    if not title.strip():
        errors.append("Title is empty")

    script_text = script.get("script", "").lower()
    if not script_text.strip():
        errors.append("Script body is empty")
    for banned in _get_banned():
        if len(banned) > 4 and banned in script_text:
            errors.append(f"Banned topic detected: '{banned}'")

    policy_risks = [
        "guaranteed to cure", "you should invest", "this is not financial advice",
        "as a doctor", "legally you must",
    ]
    for risk in policy_risks:
        if risk in script_text:
            errors.append(f"Policy-risk phrase detected: '{risk}'")

    sources = script.get("sources", [])
    claim_indicators = re.findall(
        r"\d+%|\d+ times|\d+ hours|\bmost\b|\bevery\b|\balways\b|\bnever\b", script_text
    )
    if claim_indicators and not sources:
        errors.append("Script contains quantified claims but no sources provided")

    words = len(script.get("script", "").split())
    if words < 50:
        errors.append(f"Script is only {words} words — too short")
    if words > 150:
        errors.append(f"Script is {words} words — likely too long for 45s")
    return {"passed": not errors, "reason": "; ".join(errors) if errors else None}


def _fraction(value: Any) -> float | None:
    return media_probe.parse_frame_rate(value)


def _extract_frame(path: Path, at_s: float) -> bytes:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("ffmpeg is required for visible-caption pixel QA")
    cmd = [
        executable, "-hide_banner", "-loglevel", "error", "-ss", f"{at_s:.3f}",
        "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
    if result.returncode != 0 or not result.stdout:
        raise RuntimeError(f"could not decode QA frame at {at_s:.3f}s: {result.stderr[-800:].decode('utf-8', 'replace')}")
    return result.stdout


def _visible_caption_samples(video_path: Path, cues: list[dict], duration_s: float) -> dict:
    """Check actual decoded lower-caption-band pixels at cue times.

    This is intentionally a pixel-presence check, not OCR: it detects bright
    caption glyph pixels in the known ASS caption band, but does not certify the
    semantic correctness of the displayed words. Human review remains required.
    """
    if not cues:
        raise RuntimeError("no caption cues available for pixel QA")
    indices = sorted({0, len(cues) // 2, len(cues) - 1})
    samples = []
    for index in indices:
        cue = cues[index]
        at_s = (float(cue["start_ms"]) + float(cue["end_ms"])) / 2000.0
        at_s = min(max(at_s, 0.05), max(0.05, duration_s - 0.08))
        raw = _extract_frame(video_path, at_s)
        try:
            from PIL import Image
            image = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception as exc:
            raise RuntimeError(f"decoded frame is not a readable PNG: {type(exc).__name__}") from exc
        if image.size != (1080, 1920):
            raise RuntimeError(f"decoded QA frame dimensions are {image.size}, expected (1080, 1920)")
        # ASS Default/Highlight styles use bottom-center alignment and a 360px
        # margin; the ROI excludes top scene banners and story-card copy.
        roi = image.crop((120, 1280, 960, 1740)).convert("L")
        bright = roi.point(lambda value: 255 if value >= 215 else 0)
        bright_pixels = bright.histogram()[255]
        # A one-word cue rendered at the contract font size produces well over
        # this floor; an uncaptioned dark card produces zero or very few pixels.
        visible = bright_pixels >= 45
        samples.append({
            "cue_index": index,
            "cue_text": str(cue.get("text", ""))[:160],
            "sample_time_s": round(at_s, 3),
            "bright_pixels_in_caption_roi": bright_pixels,
            "visible": visible,
            "roi_xyxy": [120, 1280, 960, 1740],
            "threshold_luma": 215,
        })
    if not all(sample["visible"] for sample in samples):
        misses = [sample for sample in samples if not sample["visible"]]
        raise RuntimeError(
            "caption pixels were not visible in one or more decoded cue frames: "
            + ", ".join(f"{s['sample_time_s']}s={s['bright_pixels_in_caption_roi']}px" for s in misses)
        )
    return {"samples": samples, "method": "decoded-frame luminance threshold in ASS caption ROI", "ocr": False}


def _measure_loudness(path: Path) -> float:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("ffmpeg is required for independent audio loudness QA")
    cmd = [
        executable, "-hide_banner", "-nostats", "-i", str(path),
        "-filter:a", "loudnorm=print_format=json", "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=90, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg loudness measurement failed: {result.stderr[-1000:]}")
    match = re.search(r'"input_i"\s*:\s*"(-?inf|-?[0-9]+(?:\.[0-9]+)?)"', result.stderr)
    if not match:
        raise RuntimeError("ffmpeg did not report an integrated loudness value")
    value = float(match.group(1)) if match.group(1) != "-inf" else float("-inf")
    if not math.isfinite(value):
        raise RuntimeError(f"integrated loudness is not finite: {value}")
    return value


def _scene_contract_report(render_info: dict) -> dict:
    plan = render_info.get("scene_plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("scenes"), list) or not plan["scenes"]:
        raise RuntimeError("render contract plan is missing")
    reported = plan.get("sha256")
    unhashed = dict(plan)
    unhashed.pop("sha256", None)
    actual = hashlib.sha256(
        json.dumps(unhashed, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if reported != actual or render_info.get("scene_plan_sha256") != actual:
        raise RuntimeError("scene plan digest does not match the supplied storyboard plan")
    if plan.get("contract_version") != "shorts-render-v1":
        raise RuntimeError("unsupported storyboard render contract version")
    if plan.get("width") != 1080 or plan.get("height") != 1920 or plan.get("fps") != 30:
        raise RuntimeError("render plan does not match the v1 output profile")
    return {
        "contract_version": plan["contract_version"],
        "scene_count": len(plan["scenes"]),
        "total_frames": plan.get("total_frames"),
        "fps": plan["fps"],
        "sha256": actual,
        "scene_boundaries_frames": [scene.get("start_frame") for scene in plan["scenes"]],
    }


def _verified_render_inputs(inputs: Any, snapshot: Any, scene_count: int) -> dict:
    """Validate the path-free input hashes against the rights snapshot."""
    if not isinstance(inputs, dict) or set(inputs) != {
        "audio_sha256", "font_sha256", "scene_assets", "music_sha256", "captions_sha256"
    }:
        raise RuntimeError("render input hash manifest is missing or malformed")
    for key in ("audio_sha256", "font_sha256", "captions_sha256"):
        if not isinstance(inputs[key], str) or not re.fullmatch(r"[0-9a-f]{64}", inputs[key]):
            raise RuntimeError(f"render input {key} is not a lowercase SHA-256 digest")
    scene_assets = inputs["scene_assets"]
    if not isinstance(scene_assets, list) or len(scene_assets) != scene_count:
        raise RuntimeError("scene asset hash list does not match the storyboard scene count")

    expected = {(inputs["audio_sha256"], "voice"), (inputs["font_sha256"], "font")}
    normalized_scene_assets = []
    for item in scene_assets:
        if item is None:
            normalized_scene_assets.append(None)
            continue
        if (
            not isinstance(item, dict)
            or set(item) != {"asset_type", "sha256"}
            or item.get("asset_type") not in {"image", "video"}
            or not isinstance(item.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
        ):
            raise RuntimeError("scene asset input hash is malformed")
        expected.add((item["sha256"], item["asset_type"]))
        normalized_scene_assets.append({"asset_type": item["asset_type"], "sha256": item["sha256"]})

    music_sha256 = inputs["music_sha256"]
    if music_sha256 is not None:
        if not isinstance(music_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", music_sha256):
            raise RuntimeError("music input hash is malformed")
        expected.add((music_sha256, "audio"))
    if not isinstance(snapshot, list):
        raise RuntimeError("rights snapshot is malformed")
    actual = set()
    for item in snapshot:
        if not isinstance(item, dict):
            raise RuntimeError("rights snapshot entry is malformed")
        actual.add((item.get("subject_sha256"), item.get("asset_type")))
    if actual != expected or len(actual) != len(snapshot):
        raise RuntimeError("render input hashes do not match the hash-bound rights snapshot")

    return {
        "audio_sha256": inputs["audio_sha256"],
        "font_sha256": inputs["font_sha256"],
        "scene_assets": normalized_scene_assets,
        "music_sha256": music_sha256,
        "captions_sha256": inputs["captions_sha256"],
    }


def check_render(render_info: dict) -> dict:
    """QA Gate #2: independently inspect encoded MP4 and visible caption pixels."""
    errors: list[str] = []
    report: dict[str, Any] = {
        "report_version": QA_REPORT_VERSION,
        "passed": False,
        "reason": None,
        "output_path": None,
        "output_sha256": None,
        "probe": None,
        "loudness_lufs": None,
        "captions": None,
        "rights": None,
        "scene_contract": None,
        "render_inputs": None,
    }
    if not isinstance(render_info, dict):
        return {**report, "reason": "render_info must be an object"}

    path_value = render_info.get("video_path")
    if not isinstance(path_value, (str, Path)) or not str(path_value).strip():
        errors.append("rendered video path is missing")
        video_path = None
    else:
        video_path = Path(path_value)
        report["output_path"] = str(video_path)
        try:
            report["output_sha256"] = rights.sha256_file(video_path)
        except rights.RightsError as exc:
            errors.append(str(exc))
            video_path = None

    probe_info = None
    if video_path is not None:
        try:
            probe_info = media_probe.probe(video_path)
            report["probe"] = probe_info
        except media_probe.MediaProbeError as exc:
            errors.append(f"independent ffprobe failed: {exc}")

    video_duration = audio_duration = None
    if probe_info is not None:
        streams = probe_info["streams"]
        video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
        audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
        if len(video_streams) != 1:
            errors.append(f"MP4 must contain exactly one video stream (found {len(video_streams)})")
        if len(audio_streams) != 1:
            errors.append(f"MP4 must contain exactly one audio stream (found {len(audio_streams)})")
        video = video_streams[0] if video_streams else {}
        audio = audio_streams[0] if audio_streams else {}

        if video.get("width") != 1080 or video.get("height") != 1920:
            errors.append(f"encoded resolution is {video.get('width')}x{video.get('height')}; required 1080x1920")
        if video.get("codec_name") != "h264":
            errors.append(f"encoded video codec is {video.get('codec_name')!r}; required h264")
        if video.get("pix_fmt") != "yuv420p":
            errors.append(f"encoded pixel format is {video.get('pix_fmt')!r}; required yuv420p")
        avg_rate = _fraction(video.get("avg_frame_rate"))
        real_rate = _fraction(video.get("r_frame_rate"))
        if avg_rate is None or abs(avg_rate - 30.0) > 0.02:
            errors.append(f"encoded average frame rate is {video.get('avg_frame_rate')!r}; required 30 fps CFR")
        if real_rate is None or abs(real_rate - 30.0) > 0.02:
            errors.append(f"encoded nominal frame rate is {video.get('r_frame_rate')!r}; required 30 fps CFR")
        if audio and audio.get("codec_name") != "aac":
            errors.append(f"encoded audio codec is {audio.get('codec_name')!r}; required aac")
        if audio and str(audio.get("sample_rate")) != "48000":
            errors.append(f"encoded audio sample rate is {audio.get('sample_rate')!r}; required 48000 Hz")
        format_name = probe_info.get("format", {}).get("format_name", "")
        if "mp4" not in str(format_name).split(","):
            errors.append(f"container format is {format_name!r}; required MP4")
        try:
            video_duration = media_probe.duration_seconds(probe_info, "video")
            audio_duration = media_probe.duration_seconds(probe_info, "audio")
            container_duration = media_probe.duration_seconds(probe_info)
            if not (15.0 <= container_duration <= 60.0):
                errors.append(f"encoded duration is {container_duration:.3f}s; required 15–60s")
            if abs(video_duration - audio_duration) > 0.75:
                errors.append(f"audio/video stream duration mismatch is {abs(video_duration-audio_duration):.3f}s")
            report["probe"] = {
                "container": format_name,
                "container_duration_s": round(container_duration, 6),
                "video_duration_s": round(video_duration, 6),
                "audio_duration_s": round(audio_duration, 6),
                "video_codec": video.get("codec_name"),
                "width": video.get("width"),
                "height": video.get("height"),
                "pixel_format": video.get("pix_fmt"),
                "avg_frame_rate": video.get("avg_frame_rate"),
                "r_frame_rate": video.get("r_frame_rate"),
                "video_frames": video.get("nb_frames"),
                "audio_codec": audio.get("codec_name"),
                "audio_sample_rate": audio.get("sample_rate"),
                "audio_channels": audio.get("channels"),
                "audio_stream_count": len(audio_streams),
                "video_stream_count": len(video_streams),
            }
        except media_probe.MediaProbeError as exc:
            errors.append(f"encoded duration could not be verified: {exc}")

        if video_path is not None and audio_streams:
            try:
                loudness = _measure_loudness(video_path)
                report["loudness_lufs"] = round(loudness, 2)
                if not (-16.0 <= loudness <= -12.0):
                    errors.append(f"measured integrated loudness is {loudness:.2f} LUFS; target is −14 ±2 LUFS")
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"output loudness measurement failed: {exc}")

    # Captions are verified from the immutable VTT text snapshot passed by the
    # renderer plus decoded output pixels. QA never reopens the mutable source
    # pathname after rendering.
    caption_text = render_info.get("captions_text")
    try:
        if not isinstance(caption_text, str):
            raise RuntimeError("immutable caption text snapshot is missing")
        actual_caption_hash = hashlib.sha256(caption_text.encode("utf-8")).hexdigest()
        if actual_caption_hash != render_info.get("captions_sha256"):
            raise RuntimeError("caption snapshot digest does not match render metadata")
        if audio_duration is None:
            raise RuntimeError("encoded audio duration was not available")
        validation = captions.validate_captions_text(caption_text, audio_duration, require_sync=True)
        if not validation["passed"]:
            raise RuntimeError(validation["reason"])
        cue_list, parse_errors = captions.parse_cues(caption_text)
        if parse_errors:
            raise RuntimeError("malformed WebVTT cues: " + "; ".join(parse_errors[:3]))
        if video_path is None:
            raise RuntimeError("rendered MP4 could not be opened")
        pixels = _visible_caption_samples(video_path, cue_list, audio_duration)
        report["captions"] = {
            "source_sha256": actual_caption_hash,
            "cue_count": len(cue_list),
            "last_cue_end_s": validation.get("last_cue_end_s"),
            "sync_checked_against_encoded_audio": True,
            "visible_pixels": pixels,
        }
    except (OSError, UnicodeDecodeError, RuntimeError, subprocess.TimeoutExpired) as exc:
        errors.append(f"caption QA failed: {exc}")

    # Verify the renderer's storyboard plan is internally consistent. Pixel
    # sensitivity is covered by real-render regression tests and the contract
    # renders visual/keyword/timing labels directly into frames.
    try:
        report["scene_contract"] = _scene_contract_report(render_info)
    except RuntimeError as exc:
        errors.append(f"scene contract QA failed: {exc}")

    snapshot = render_info.get("rights_snapshot")
    expected_snapshot_hash = render_info.get("rights_snapshot_sha256")
    try:
        actual_snapshot_hash = rights.canonical_json_sha256(snapshot)
        if actual_snapshot_hash != expected_snapshot_hash:
            raise rights.RightsError("rights snapshot digest mismatch")
        allowed, reason = rights.verify_snapshot(snapshot, "render")
        if not allowed:
            raise rights.RightsError(reason)
        report["rights"] = {
            "passed": True,
            "snapshot_sha256": actual_snapshot_hash,
            "asset_count": len(snapshot),
            "snapshot": snapshot,
        }
    except (rights.RightsError, TypeError, ValueError) as exc:
        errors.append(f"rights QA failed: {exc}")
        report["rights"] = {"passed": False, "reason": str(exc), "snapshot": snapshot}

    try:
        scene_count = report["scene_contract"]["scene_count"]
        report["render_inputs"] = _verified_render_inputs(
            render_info.get("render_inputs"), snapshot, scene_count
        )
        if (
            not isinstance(report["captions"], dict)
            or report["captions"].get("source_sha256")
            != report["render_inputs"]["captions_sha256"]
        ):
            raise RuntimeError("caption QA digest does not match the render input manifest")
    except (KeyError, RuntimeError, TypeError) as exc:
        errors.append(f"render input QA failed: {exc}")

    report["passed"] = not errors
    report["reason"] = "; ".join(errors) if errors else None
    return report


def verify_publishable(
    video_id: int,
    video_path: str | Path | None,
    content_hash: str,
    *,
    expected_rights_snapshot_sha256: str | None = None,
) -> tuple[bool, str]:
    """Check the persisted technical QA attestation and current upload rights.

    This is intentionally separate from the human approval record. A valid
    approval cannot convert a QA failure or rights gap into a publishable file.
    If an approval supplies ``expected_rights_snapshot_sha256``, the current
    render attestation must still reference that exact manifest digest.
    """
    if expected_rights_snapshot_sha256 is not None and (
        not isinstance(expected_rights_snapshot_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_rights_snapshot_sha256)
    ):
        return False, "approval has a malformed rights snapshot digest"
    try:
        from agent.modules import db

        conn = db.get_conn()
        row = conn.execute(
            "SELECT render_path, render_qa_ok, render_qa_json, render_output_sha256 "
            "FROM videos WHERE id=?",
            (video_id,),
        ).fetchone()
        conn.close()
    except Exception as exc:  # state unavailable means no publish
        return False, f"render QA state could not be read ({type(exc).__name__}); refusing"
    if row is None:
        return False, "video record is missing; render QA is not attestable"
    if row["render_qa_ok"] != 1:
        return False, "render QA has not passed; refusing approval/publish"
    recorded_path = row["render_path"]
    requested_path = video_path or recorded_path
    if not recorded_path or Path(recorded_path).resolve() != Path(requested_path).resolve():
        return False, "requested output path does not match the QA-attested render"
    if not content_hash or row["render_output_sha256"] != content_hash:
        return False, "output hash does not match the QA-attested render"
    try:
        report = json.loads(row["render_qa_json"] or "")
    except (TypeError, json.JSONDecodeError):
        return False, "persisted render QA report is missing or malformed"
    if not isinstance(report, dict):
        return False, "persisted render QA report is not an object"
    if report.get("report_version") != QA_REPORT_VERSION or report.get("passed") is not True:
        return False, "persisted render QA report is not a passing M3 attestation"
    if report.get("output_sha256") != content_hash:
        return False, "persisted QA output digest does not match the file"
    probe_report = report.get("probe")
    if not isinstance(probe_report, dict):
        return False, "persisted QA report has no independent ffprobe result"
    avg_frame_rate = probe_report.get("avg_frame_rate") if isinstance(probe_report, dict) else None
    if (
        not isinstance(probe_report, dict)
        or probe_report.get("video_codec") != "h264"
        or probe_report.get("audio_codec") != "aac"
        or probe_report.get("width") != 1080
        or probe_report.get("height") != 1920
        or not isinstance(avg_frame_rate, str)
        or avg_frame_rate not in {"30/1", "30/1.0"}
        or probe_report.get("audio_stream_count") != 1
    ):
        return False, "persisted ffprobe result does not meet the M3 MP4 profile"
    caption_report = report.get("captions")
    visible = caption_report.get("visible_pixels", {}).get("samples") if isinstance(caption_report, dict) else None
    if (
        not isinstance(caption_report, dict)
        or caption_report.get("sync_checked_against_encoded_audio") is not True
        or not isinstance(visible, list)
        or not visible
        or not all(isinstance(sample, dict) and sample.get("visible") is True for sample in visible)
    ):
        return False, "persisted QA report has no passing visible-caption pixel evidence"
    scene_report = report.get("scene_contract")
    if (
        not isinstance(scene_report, dict)
        or scene_report.get("contract_version") != "shorts-render-v1"
        or not scene_report.get("sha256")
    ):
        return False, "persisted QA report has no valid storyboard render contract"
    rights_report = report.get("rights")
    if not isinstance(rights_report, dict) or rights_report.get("passed") is not True:
        return False, "render rights attestation is missing or failed"
    snapshot = rights_report.get("snapshot")
    snapshot_hash = rights.canonical_json_sha256(snapshot)
    if rights_report.get("snapshot_sha256") != snapshot_hash:
        return False, "persisted rights snapshot digest is invalid"
    try:
        render_inputs = _verified_render_inputs(
            report.get("render_inputs"), snapshot, scene_report.get("scene_count")
        )
    except (RuntimeError, TypeError) as exc:
        return False, f"persisted render input manifest is invalid: {exc}"
    if caption_report.get("source_sha256") != render_inputs["captions_sha256"]:
        return False, "persisted caption digest does not match the render input manifest"
    if expected_rights_snapshot_sha256 is not None and snapshot_hash != expected_rights_snapshot_sha256:
        return False, "rights snapshot hash does not match the manifest bound to this approval"
    allowed, reason = rights.verify_snapshot(
        snapshot,
        ["render", "platform_upload", "public_distribution"],
        required_usage="commercial",
    )
    if not allowed:
        return False, f"publish rights recheck failed: {reason}"
    return True, "render QA, output hash, and publish rights are valid"


def persisted_rights_snapshot_sha256(video_id: int, content_hash: str) -> str | None:
    """Return the exact rights-manifest digest in a passing attestation.

    Callers must run ``verify_publishable`` before using this digest to grant
    an approval; this helper only extracts the hash-bound persisted value.
    """
    try:
        from agent.modules import db

        conn = db.get_conn()
        try:
            row = conn.execute(
                "SELECT render_qa_ok, render_qa_json, render_output_sha256 "
                "FROM videos WHERE id=?",
                (video_id,),
            ).fetchone()
        finally:
            conn.close()
    except Exception:
        return None
    if row is None or row["render_qa_ok"] != 1 or row["render_output_sha256"] != content_hash:
        return None
    try:
        report = json.loads(row["render_qa_json"] or "")
    except (TypeError, json.JSONDecodeError):
        return None
    if (
        not isinstance(report, dict)
        or report.get("report_version") != QA_REPORT_VERSION
        or report.get("passed") is not True
        or report.get("output_sha256") != content_hash
    ):
        return None
    rights_report = report.get("rights")
    if not isinstance(rights_report, dict) or rights_report.get("passed") is not True:
        return None
    snapshot = rights_report.get("snapshot")
    try:
        digest = rights.canonical_json_sha256(snapshot)
    except (TypeError, ValueError):
        return None
    if rights_report.get("snapshot_sha256") != digest or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    return digest
