from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from agent.modules import qa, render, rights
from agent.modules.render_contract import FONT_PATH


def _write_record(asset: Path, root: Path, asset_type: str, evidence_name: str, evidence_bytes: bytes) -> None:
    evidence_path = root / "evidence" / evidence_name
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_bytes(evidence_bytes)
    subject_hash = hashlib.sha256(asset.read_bytes()).hexdigest()
    record = {
        "schema_version": 1,
        "subject": {"sha256": subject_hash, "asset_type": asset_type, "filename": asset.name},
        "provenance": {
            "kind": "generated" if asset_type == "voice" else "package",
            "reference": "file://m3-real-render-test",
            "item_id": f"integration-fixture-{asset_type}",
            "creator": "M3 local integration test",
        },
        "license": {
            "id": "test-only-render-permission",
            "uri": "file://m3-real-render-test/terms",
            "evidence_path": f"evidence/{evidence_name}",
            "evidence_sha256": hashlib.sha256(evidence_bytes).hexdigest(),
        },
        "permissions": {
            "actions": ["render", "platform_upload", "public_distribution"],
            "usage": "personal",
            "attribution_required": False,
            "attribution_text": None,
        },
        "restrictions": ["test artifact only; not a production voice or media license"],
        "verification": {
            "status": "verified",
            "verified_by": "M3 automated integration fixture",
            "verified_at": "2026-12-06T12:00:00+05:30",
            "method": "locally generated test asset and deterministic fixture record",
        },
    }
    record_dir = root / "records"
    record_dir.mkdir(parents=True, exist_ok=True)
    (record_dir / f"{subject_hash}.json").write_text(
        json.dumps(record, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )


def _ffmpeg(*args: str) -> None:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
        capture_output=True, text=True, timeout=90, check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="real-render evidence requires the isolated FFmpeg/ffprobe toolchain",
)
def test_real_render_ffprobe_and_visible_caption_qa(tmp_path, monkeypatch):
    """Real isolated FFmpeg integration; no network, provider, or model calls."""
    registry = tmp_path / "rights"
    monkeypatch.setattr(rights, "ASSET_RIGHTS_ROOT", registry)
    monkeypatch.setattr(render, "notify", lambda *_args, **_kwargs: None)

    audio_path = tmp_path / "local_test_tone.wav"
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=15",
        "-filter:a", "volume=0.12", "-c:a", "pcm_s16le", str(audio_path),
    )
    vtt_path = tmp_path / "captions.vtt"
    vtt_path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\nFIRST TEST CAPTION\n\n"
        "00:00:07.000 --> 00:00:09.000\nMIDDLE TEST CAPTION\n\n"
        "00:00:12.000 --> 00:00:14.000\nFINAL TEST CAPTION\n",
        encoding="utf-8",
    )

    _write_record(
        audio_path, registry, "voice", "test-tone-rights.txt",
        b"Synthetic sine-wave test fixture only; not a production voice asset.\n",
    )
    font_evidence = (FONT_PATH.parents[1] / "rights" / "evidence" / "dejavu-fonts-debian-copyright.txt").read_bytes()
    _write_record(FONT_PATH, registry, "font", "font-license.txt", font_evidence)

    script_data = {
        "render_mode": "cards",
        "scene_list": [
            {"time_s": 0, "visual": "A cobalt clock opens", "search_keyword": "blue clock"},
            {"time_s": 5, "visual": "A paper plane turns", "search_keyword": "paper plane"},
            {"time_s": 10, "visual": "A copper door closes", "search_keyword": "copper door"},
        ],
    }
    tts_data = {
        "audio_path": str(audio_path),
        "vtt_path": str(vtt_path),
        "duration_s": 15.0,
        "provider": "synthetic-test-tone",
        "rights_asset_type": "voice",
    }
    render_info = render.render_short(901, script_data, tts_data, [], None, tmp_path / "renders")
    report = qa.check_render(render_info)
    assert report["passed"], report["reason"]
    assert report["probe"]["video_codec"] == "h264"
    assert (report["probe"]["width"], report["probe"]["height"]) == (1080, 1920)
    assert report["probe"]["avg_frame_rate"] == "30/1"
    assert report["probe"]["audio_codec"] == "aac"
    assert report["captions"]["cue_count"] == 3
    assert len(report["captions"]["visible_pixels"]["samples"]) == 3
    assert all(sample["visible"] for sample in report["captions"]["visible_pixels"]["samples"])
    assert report["rights"]["passed"] is True

    # Renderer-supplied claims are not the QA source of truth.
    forged_claims = dict(render_info, width=1, height=1, duration_s=999, has_captions=False)
    second_report = qa.check_render(forged_claims)
    assert second_report["passed"], second_report["reason"]

    artifact_dir = os.environ.get("SHORTS_TEST_ARTIFACT_DIR")
    if artifact_dir:
        destination = Path(artifact_dir)
        destination.mkdir(parents=True, exist_ok=True)
        artifact_video = destination / "m3-synthetic-scene-card-test.mp4"
        shutil.copy2(render_info["video_path"], artifact_video)
        artifact_report = dict(report)
        artifact_report["output_path"] = str(artifact_video)
        (destination / "m3-synthetic-scene-card-test.qa.json").write_text(
            json.dumps(artifact_report, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )


def test_malformed_mp4_is_rejected_by_independent_probe(tmp_path, monkeypatch):
    output = tmp_path / "malformed.mp4"
    output.write_bytes(b"not an MP4 container")
    vtt = tmp_path / "caps.vtt"
    vtt.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\ntext\n", encoding="utf-8")
    fake_plan = {
        "contract_version": "shorts-render-v1", "width": 1080, "height": 1920, "fps": 30,
        "audio_duration_s": 15, "total_frames": 450,
        "scenes": [{"index": 0, "start_s": 0.0, "start_frame": 0, "end_frame": 450,
                    "end_s": 15.0, "start_label": "00:00.0", "end_label": "00:15.0",
                    "visual": "text", "search_keyword": "test"}],
    }
    from agent.modules.rights import canonical_json_sha256
    plan_payload = dict(fake_plan)
    plan_payload["sha256"] = canonical_json_sha256({k: v for k, v in fake_plan.items() if k != "sha256"})
    plan_payload["sha256"] = __import__("hashlib").sha256(
        json.dumps(fake_plan, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    # A malformed output must fail regardless of renderer-declared dimensions.
    info = {
        "video_path": str(output), "captions_path": str(vtt), "captions_sha256": hashlib.sha256(vtt.read_bytes()).hexdigest(),
        "scene_plan": plan_payload, "scene_plan_sha256": plan_payload["sha256"],
        "rights_snapshot": [], "rights_snapshot_sha256": canonical_json_sha256([]),
        "width": 1080, "height": 1920, "duration_s": 15, "has_captions": True,
    }
    report = qa.check_render(info)
    assert report["passed"] is False
    assert "independent ffprobe failed" in report["reason"]


def test_stock_mode_never_falls_back_to_scene_cards(tmp_path, monkeypatch):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"stub")
    vtt = tmp_path / "captions.vtt"
    vtt.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nword\n", encoding="utf-8")
    monkeypatch.setattr(render.media_probe, "probe", lambda _p: {
        "streams": [{"codec_type": "audio", "duration": "5"}], "format": {"duration": "5"}
    })
    monkeypatch.setattr(render.media_probe, "duration_seconds", lambda *_a, **_k: 5.0)
    monkeypatch.setattr(render.captions, "validate_captions", lambda *_a, **_k: {"passed": True, "reason": ""})
    with pytest.raises(render.RenderError, match="no clips were selected"):
        render.render_short(
            902,
            {"render_mode": "stock", "scene_list": [{"time_s": 0, "visual": "scene", "search_keyword": "scene"}]},
            {"audio_path": str(audio), "vtt_path": str(vtt), "duration_s": 5},
            [], None, tmp_path / "out",
        )


def test_render_uses_hash_bound_input_snapshots_after_source_paths_are_replaced(
    tmp_path, monkeypatch
):
    """No renderer/QA stage may reopen a source path after rights verification."""
    from PIL import Image

    from agent.modules import qa, render_contract

    registry = tmp_path / "rights"
    monkeypatch.setattr(rights, "ASSET_RIGHTS_ROOT", registry)
    monkeypatch.setattr(render, "notify", lambda *_args, **_kwargs: None)

    audio_path = tmp_path / "voice.wav"
    audio_path.write_bytes(b"approved voice snapshot bytes")
    caption_path = tmp_path / "captions.vtt"
    caption_path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\nFIRST SNAPSHOT CAPTION\n\n"
        "00:00:07.000 --> 00:00:09.000\nMIDDLE SNAPSHOT CAPTION\n\n"
        "00:00:12.000 --> 00:00:14.000\nFINAL SNAPSHOT CAPTION\n",
        encoding="utf-8",
    )
    font_path = tmp_path / "approved-font.ttf"
    shutil.copy2(FONT_PATH, font_path)
    monkeypatch.setattr(render, "FONT_PATH", font_path)
    monkeypatch.setattr(render_contract, "FONT_PATH", font_path)
    image_path = tmp_path / "scene.png"
    Image.new("RGB", (320, 480), (30, 60, 90)).save(image_path)
    music_path = tmp_path / "music.wav"
    music_path.write_bytes(b"approved music snapshot bytes")

    originals = {
        audio_path: audio_path.read_bytes(),
        caption_path: caption_path.read_bytes(),
        font_path: font_path.read_bytes(),
        image_path: image_path.read_bytes(),
        music_path: music_path.read_bytes(),
    }
    _write_record(audio_path, registry, "voice", "voice.txt", b"test voice rights evidence\n")
    _write_record(font_path, registry, "font", "font.txt", b"test font rights evidence\n")
    _write_record(image_path, registry, "image", "image.txt", b"test image rights evidence\n")
    _write_record(music_path, registry, "audio", "music.txt", b"test music rights evidence\n")

    real_check_assets = rights.check_assets
    replacements = []

    def verify_then_replace_sources(assets, action="render"):
        checked_assets = [
            (Path(item["path"]), item["asset_type"]) for item in assets
        ]
        assert {asset_type for _, asset_type in checked_assets} == {"voice", "font", "image", "audio"}
        assert all(path not in originals and path.is_file() for path, _ in checked_assets)
        expected_checked = {
            ("voice", hashlib.sha256(originals[audio_path]).hexdigest()),
            ("font", hashlib.sha256(originals[font_path]).hexdigest()),
            ("image", hashlib.sha256(originals[image_path]).hexdigest()),
            ("audio", hashlib.sha256(originals[music_path]).hexdigest()),
        }
        actual_checked = {
            (asset_type, hashlib.sha256(path.read_bytes()).hexdigest())
            for path, asset_type in checked_assets
        }
        assert actual_checked == expected_checked
        snapshot = real_check_assets(assets, action)
        for source in originals:
            source.write_bytes(b"unapproved replacement after rights check")
            replacements.append(source)
        return snapshot

    monkeypatch.setattr(rights, "check_assets", verify_then_replace_sources)

    def fake_probe(path, timeout_s=30):
        if Path(path).suffix == ".wav":
            return {
                "streams": [{"codec_type": "audio", "duration": "15.0"}],
                "format": {"duration": "15.0"},
            }
        return {
            "streams": [
                {
                    "codec_type": "video", "codec_name": "h264", "width": 1080,
                    "height": 1920, "pix_fmt": "yuv420p", "avg_frame_rate": "30/1",
                    "r_frame_rate": "30/1", "duration": "15.0", "nb_frames": "450",
                },
                {
                    "codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
                    "channels": 2, "duration": "15.0",
                },
            ],
            "format": {"duration": "15.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
        }

    monkeypatch.setattr(render.media_probe, "probe", fake_probe)

    def assert_snapshot_segment(asset, art_path, output, _frames):
        assert asset["path"].read_bytes() == originals[image_path]
        assert asset["path"] != image_path
        assert art_path.is_file()
        output.write_bytes(b"synthetic segment")

    monkeypatch.setattr(render, "_render_scene_segment", assert_snapshot_segment)

    def assert_snapshot_timeline(*, segment_paths, audio_path: Path, music, output, **_kwargs):
        assert len(segment_paths) == 1
        assert audio_path.read_bytes() == originals[Path(tmp_path / "voice.wav")]
        assert audio_path != Path(tmp_path / "voice.wav")
        assert music is not None
        assert Path(music["local_path"]).read_bytes() == originals[music_path]
        assert Path(music["local_path"]) != music_path
        output.write_bytes(b"synthetic assembled media")

    monkeypatch.setattr(render, "_assemble_timeline", assert_snapshot_timeline)

    def assert_snapshot_captions(normalized, vtt_path, output, duration_s, video_id, *, font_path):
        assert Path(normalized).read_bytes() == b"synthetic assembled media"
        assert duration_s == 15.0 and video_id == 903
        assert Path(vtt_path).read_bytes() == originals[caption_path]
        assert Path(vtt_path) != caption_path
        assert Path(font_path).read_bytes() == originals[font_path_source]
        output.write_bytes(b"synthetic final MP4")

    font_path_source = font_path
    monkeypatch.setattr(render, "_burn_or_export", assert_snapshot_captions)

    render_info = render.render_short(
        903,
        {
            "render_mode": "stock",
            "scene_list": [{"time_s": 0, "visual": "A blue clock turns", "search_keyword": "blue clock"}],
        },
        {"audio_path": str(audio_path), "vtt_path": str(caption_path), "duration_s": 15.0},
        [{"scene_index": 0, "asset_type": "image", "local_path": str(image_path), "keyword": "blue clock"}],
        {"asset_type": "audio", "local_path": str(music_path)},
        tmp_path / "renders",
    )

    assert set(replacements) == set(originals)
    assert all(path.read_bytes() != originals[path] for path in originals)
    assert render_info["audio_sha256"] == hashlib.sha256(originals[audio_path]).hexdigest()
    assert render_info["captions_sha256"] == hashlib.sha256(originals[caption_path]).hexdigest()
    assert render_info["captions_text"] == originals[caption_path].decode("utf-8")
    assert render_info["font_sha256"] == hashlib.sha256(originals[font_path]).hexdigest()
    assert render_info["render_inputs"]["scene_assets"] == [
        {"asset_type": "image", "sha256": hashlib.sha256(originals[image_path]).hexdigest()}
    ]
    assert render_info["render_inputs"]["music_sha256"] == hashlib.sha256(originals[music_path]).hexdigest()

    monkeypatch.setattr(qa, "_measure_loudness", lambda _p: -14.0)
    monkeypatch.setattr(qa, "_visible_caption_samples", lambda *_a, **_k: {
        "samples": [{"cue_index": 0, "visible": True}], "method": "test pixels", "ocr": False,
    })
    qa_report = qa.check_render(render_info)
    assert qa_report["passed"], qa_report["reason"]
    assert qa_report["render_inputs"]["captions_sha256"] == render_info["captions_sha256"]

    tampered_info = {
        **render_info,
        "render_inputs": {**render_info["render_inputs"], "audio_sha256": "0" * 64},
    }
    tampered_report = qa.check_render(tampered_info)
    assert tampered_report["passed"] is False
    assert "render input hashes do not match" in tampered_report["reason"]
