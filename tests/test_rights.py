from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from agent.modules import rights


ACTIONS = ["render", "platform_upload", "public_distribution"]


def _record_for(
    asset: Path,
    registry: Path,
    *,
    asset_type="voice",
    actions=None,
    status="verified",
    usage="personal",
    attribution_required=False,
    attribution_text=None,
) -> Path:
    evidence_path = registry / "evidence" / "license.txt"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text("Test-only rights evidence; no external asset or service.", encoding="utf-8")
    record = {
        "schema_version": 1,
        "subject": {
            "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(),
            "asset_type": asset_type,
            "filename": asset.name,
        },
        "provenance": {
            "kind": "first_party",
            "reference": "file://test-fixture",
            "item_id": "test-fixture-asset-001",
            "creator": "M3 automated regression test",
        },
        "license": {
            "id": "test-fixture-permission",
            "uri": "file://test-fixture/license",
            "evidence_path": "evidence/license.txt",
            "evidence_sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest(),
        },
        "permissions": {
            "actions": actions or ACTIONS,
            "usage": usage,
            "attribution_required": attribution_required,
            "attribution_text": attribution_text,
        },
        "restrictions": [],
        "verification": {
            "status": status,
            "verified_by": "M3 test fixture",
            "verified_at": "2026-12-06T12:00:00+05:30",
            "method": "test-only deterministic fixture",
        },
    }
    records = registry / rights.RECORDS_DIRNAME
    records.mkdir(parents=True, exist_ok=True)
    path = records / f"{record['subject']['sha256']}.json"
    path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    return path


@pytest.fixture
def registry(tmp_path, monkeypatch):
    root = tmp_path / "rights"
    (root / "records").mkdir(parents=True)
    monkeypatch.setattr(rights, "ASSET_RIGHTS_ROOT", root)
    return root


def test_bundled_font_has_hash_bound_license_evidence():
    from agent.modules.render_contract import FONT_PATH

    entry = rights.check_asset(FONT_PATH, "font", "render")
    assert entry["subject_sha256"] == "a4c5bc453ca281d90ea079e596da7ae0dfeb5777497c29ec254e76d97ff6f890"
    assert entry["asset_type"] == "font"
    assert "public_distribution" in entry["actions"]


def test_verified_record_passes_only_with_explicit_permission(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    _record_for(asset, registry)

    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")
    assert len(snapshot) == 1
    allowed, reason = rights.verify_snapshot(snapshot, ["render", "platform_upload", "public_distribution"])
    assert allowed, reason


def test_missing_record_fails_closed(registry, tmp_path):
    asset = tmp_path / "unregistered.mp4"
    asset.write_bytes(b"asset with no provenance record")
    with pytest.raises(rights.RightsError, match="no provenance-backed record"):
        rights.check_asset(asset, "video", "render")


def test_pending_evidence_is_not_a_verified_right(registry, tmp_path):
    asset = tmp_path / "pending.mp3"
    asset.write_bytes(b"pending asset")
    _record_for(asset, registry, status="pending")
    with pytest.raises(rights.RightsError, match="not verified"):
        rights.check_asset(asset, "voice", "render")


def test_hash_type_mismatch_fails_closed(registry, tmp_path):
    asset = tmp_path / "clip.mp4"
    asset.write_bytes(b"video bytes")
    _record_for(asset, registry, asset_type="image")
    with pytest.raises(rights.RightsError, match="type mismatch"):
        rights.check_asset(asset, "video", "render")


def test_modified_asset_bytes_do_not_inherit_old_rights(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"original audio")
    _record_for(asset, registry)
    asset.write_bytes(b"changed audio")
    with pytest.raises(rights.RightsError, match="no provenance-backed record"):
        rights.check_asset(asset, "voice", "render")


def test_modified_evidence_file_invalidates_rights(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    _record_for(asset, registry)
    (registry / "evidence" / "license.txt").write_text("changed", encoding="utf-8")
    with pytest.raises(rights.RightsError, match="evidence digest mismatch"):
        rights.check_asset(asset, "voice", "render")


def test_missing_provenance_field_is_rejected(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    path = _record_for(asset, registry)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["provenance"]["reference"] = ""
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(rights.RightsError, match="provenance.reference"):
        rights.check_asset(asset, "voice", "render")


def test_invalid_license_label_is_not_treated_as_evidence(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    path = _record_for(asset, registry)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["license"]["id"] = "unknown"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(rights.RightsError, match="not evidence"):
        rights.check_asset(asset, "voice", "render")


def test_duplicate_records_are_ambiguous_and_refused(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    first = _record_for(asset, registry)
    duplicate = json.loads(first.read_text(encoding="utf-8"))
    (registry / "records" / "duplicate.json").write_text(json.dumps(duplicate), encoding="utf-8")
    with pytest.raises(rights.RightsError, match="ambiguous evidence"):
        rights.check_asset(asset, "voice", "render")


def test_render_only_rights_do_not_authorize_upload_or_distribution(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    _record_for(asset, registry, actions=["render"])
    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")
    allowed, reason = rights.verify_snapshot(snapshot, ["render", "platform_upload"])
    assert allowed is False
    assert "platform_upload" in reason


def test_snapshot_detects_record_change_after_render(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    record_path = _record_for(asset, registry)
    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["permissions"]["actions"] = ["render"]
    record_path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    allowed, reason = rights.verify_snapshot(snapshot, "render")
    assert allowed is False
    assert "record changed" in reason


def test_snapshot_detects_duplicate_added_after_render(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    record_path = _record_for(asset, registry)
    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    (registry / "records" / "second.json").write_text(json.dumps(record), encoding="utf-8")
    allowed, reason = rights.verify_snapshot(snapshot, "render")
    assert allowed is False
    assert "ambiguous" in reason


def test_symlinked_asset_is_rejected(registry, tmp_path):
    asset = tmp_path / "real.mp3"
    asset.write_bytes(b"voice")
    link = tmp_path / "voice.mp3"
    link.symlink_to(asset)
    with pytest.raises(rights.RightsError, match="symlinks"):
        rights.check_asset(link, "voice", "render")


def test_evidence_path_escape_is_rejected(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    path = _record_for(asset, registry)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["license"]["evidence_path"] = "../outside.txt"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(rights.RightsError, match="relative path"):
        rights.check_asset(asset, "voice", "render")


def test_personal_only_rights_do_not_authorize_commercial_publication(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    _record_for(asset, registry, usage="personal")
    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")

    allowed, reason = rights.verify_snapshot(
        snapshot,
        ["render", "platform_upload", "public_distribution"],
        required_usage="commercial",
    )
    assert allowed is False
    assert "not 'commercial' use" in reason


def test_required_attribution_blocks_publication_until_supported(registry, tmp_path):
    asset = tmp_path / "clip.mp4"
    asset.write_bytes(b"licensed clip bytes")
    _record_for(
        asset,
        registry,
        asset_type="video",
        usage="both",
        attribution_required=True,
        attribution_text="Credit: M3 fixture creator",
    )
    snapshot = rights.check_assets([{"path": asset, "asset_type": "video"}], "render")

    render_allowed, render_reason = rights.verify_snapshot(snapshot, "render")
    assert render_allowed, render_reason
    publish_allowed, publish_reason = rights.verify_snapshot(
        snapshot,
        ["render", "platform_upload", "public_distribution"],
        required_usage="commercial",
    )
    assert publish_allowed is False
    assert "requires attribution" in publish_reason


def test_snapshot_usage_and_attribution_cannot_be_rewritten(registry, tmp_path):
    asset = tmp_path / "voice.mp3"
    asset.write_bytes(b"test audio bytes")
    _record_for(asset, registry, usage="personal")
    snapshot = rights.check_assets([{"path": asset, "asset_type": "voice"}], "render")
    snapshot[0]["usage"] = "both"

    allowed, reason = rights.verify_snapshot(snapshot, "render")
    assert allowed is False
    assert "snapshot usage does not match" in reason


def test_malformed_snapshot_policy_arguments_return_refusal_not_exception():
    allowed, reason = rights.verify_snapshot([], None)
    assert allowed is False
    assert "required action set" in reason

    allowed, reason = rights.verify_snapshot([], "render", required_usage=[])
    assert allowed is False
    assert "required usage scope" in reason
