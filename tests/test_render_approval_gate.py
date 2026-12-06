from __future__ import annotations

import hashlib
import json

import pytest

from agent.modules import approvals, db, publish, rights
from agent.modules.qa import QA_REPORT_VERSION

IDENTITY = "operator@example.com"
TOKEN = "test-approval-token-not-a-real-secret"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("SHORTS_APPROVER_ALLOWLIST", IDENTITY)
    monkeypatch.setenv("SHORTS_APPROVAL_TOKEN", TOKEN)


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "state.sqlite")
    rights_root = tmp_path / "rights"
    monkeypatch.setattr(rights, "ASSET_RIGHTS_ROOT", rights_root)
    video_file = tmp_path / "clip.mp4"
    video_file.write_bytes(b"test output bytes")

    def add_asset(name, asset_type, raw):
        path = tmp_path / name
        path.write_bytes(raw)
        evidence = rights_root / "evidence" / f"{name}.txt"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("M3 test-only rights evidence", encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        record = {
            "schema_version": 1,
            "subject": {"sha256": digest, "asset_type": asset_type, "filename": name},
            "provenance": {"kind": "first_party", "reference": "file://fixture", "item_id": name, "creator": "M3 test"},
            "license": {
                "id": "fixture-test-grant", "uri": "file://fixture/license",
                "evidence_path": f"evidence/{name}.txt",
                "evidence_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
            },
            "permissions": {
                "actions": ["render", "platform_upload", "public_distribution"],
                "usage": "both", "attribution_required": False, "attribution_text": None,
            },
            "restrictions": ["test fixture only"],
            "verification": {
                "status": "verified", "verified_by": "M3 test fixture",
                "verified_at": "2026-12-06T12:00:00+05:30", "method": "test fixture",
            },
        }
        records = rights_root / "records"
        records.mkdir(parents=True, exist_ok=True)
        (records / f"{digest}.json").write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        return path

    voice = add_asset("voice.mp3", "voice", b"synthetic fixture voice")
    font = add_asset("font.ttf", "font", b"synthetic fixture font")
    snapshot = rights.check_assets(
        [{"path": voice, "asset_type": "voice"}, {"path": font, "asset_type": "font"}],
        action="render",
    )
    output_hash = approvals.file_hash(str(video_file))
    input_sha_by_type = {item["asset_type"]: item["subject_sha256"] for item in snapshot}
    caption_sha256 = hashlib.sha256(b"test WebVTT snapshot").hexdigest()
    report = {
        "report_version": QA_REPORT_VERSION,
        "passed": True,
        "output_sha256": output_hash,
        "probe": {
            "video_codec": "h264", "audio_codec": "aac", "width": 1080, "height": 1920,
            "avg_frame_rate": "30/1", "audio_stream_count": 1,
        },
        "captions": {
            "source_sha256": caption_sha256,
            "sync_checked_against_encoded_audio": True,
            "visible_pixels": {"samples": [{"visible": True}]},
        },
        "scene_contract": {"contract_version": "shorts-render-v1", "scene_count": 0, "sha256": "test-plan-hash"},
        "render_inputs": {
            "audio_sha256": input_sha_by_type["voice"],
            "font_sha256": input_sha_by_type["font"],
            "scene_assets": [], "music_sha256": None,
            "captions_sha256": caption_sha256,
        },
        "rights": {
            "passed": True, "snapshot": snapshot,
            "snapshot_sha256": rights.canonical_json_sha256(snapshot),
        },
    }
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO videos (id, render_path, render_qa_ok, render_qa_json, "
        "render_output_sha256, render_contract_version) VALUES (1, ?, 1, ?, ?, ?)",
        (str(video_file), json.dumps(report), output_hash, "shorts-render-v1"),
    )
    conn.commit()
    conn.close()
    return video_file


@pytest.fixture
def no_upload(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("YouTube client reached despite render QA/rights refusal")
    monkeypatch.setattr(publish, "_get_youtube_service", forbidden)
    return forbidden


def _grant(state_file):
    digest = approvals.file_hash(str(state_file))
    ok, reason = approvals.grant(1, IDENTITY, TOKEN, digest)
    assert ok, reason
    return digest


def test_approval_grant_requires_persisted_qa_pass(state, configured):
    conn = db.get_conn()
    conn.execute("UPDATE videos SET render_qa_ok=0 WHERE id=?", (1,))
    conn.commit()
    conn.close()

    ok, reason = approvals.grant(1, IDENTITY, TOKEN, approvals.file_hash(str(state)))
    assert ok is False
    assert "QA has not passed" in reason


def test_qa_v1_attestation_cannot_grant_a_new_approval(state, configured):
    conn = db.get_conn()
    report = json.loads(conn.execute(
        "SELECT render_qa_json FROM videos WHERE id=?", (1,)
    ).fetchone()["render_qa_json"])
    report["report_version"] = "shorts-render-qa-v1"
    conn.execute("UPDATE videos SET render_qa_json=? WHERE id=?", (json.dumps(report), 1))
    conn.commit()
    conn.close()

    ok, reason = approvals.grant(1, IDENTITY, TOKEN, approvals.file_hash(str(state)))
    assert ok is False
    assert "not a passing M3 attestation" in reason


def test_approval_revalidation_rejects_render_input_hash_outside_rights_snapshot(
    state, configured
):
    digest = _grant(state)
    conn = db.get_conn()
    report = json.loads(conn.execute(
        "SELECT render_qa_json FROM videos WHERE id=?", (1,)
    ).fetchone()["render_qa_json"])
    report["render_inputs"]["audio_sha256"] = "0" * 64
    conn.execute("UPDATE videos SET render_qa_json=? WHERE id=?", (json.dumps(report), 1))
    conn.commit()
    conn.close()

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "render input hashes do not match" in reason


def test_approval_row_binds_the_exact_rights_manifest_hash(state, configured):
    digest = _grant(state)
    conn = db.get_conn()
    approval = conn.execute(
        "SELECT content_hash, rights_snapshot_sha256 FROM approvals WHERE video_id=?", (1,)
    ).fetchone()
    report = json.loads(conn.execute(
        "SELECT render_qa_json FROM videos WHERE id=?", (1,)
    ).fetchone()["render_qa_json"])
    conn.close()

    assert approval["content_hash"] == digest
    assert approval["rights_snapshot_sha256"] == report["rights"]["snapshot_sha256"]


def test_approval_refuses_if_rights_manifest_changes_after_review(state, configured):
    digest = _grant(state)
    conn = db.get_conn()
    report = json.loads(conn.execute(
        "SELECT render_qa_json FROM videos WHERE id=?", (1,)
    ).fetchone()["render_qa_json"])
    report["rights"]["snapshot"].reverse()
    report["rights"]["snapshot_sha256"] = rights.canonical_json_sha256(report["rights"]["snapshot"])
    conn.execute("UPDATE videos SET render_qa_json=? WHERE id=?", (json.dumps(report), 1))
    conn.commit()
    conn.close()

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "rights snapshot hash does not match" in reason


def test_legacy_approval_without_rights_manifest_hash_is_refused(state, configured):
    digest = _grant(state)
    conn = db.get_conn()
    conn.execute("UPDATE approvals SET rights_snapshot_sha256=NULL WHERE video_id=?", (1,))
    conn.commit()
    conn.close()

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "not bound to a valid rights-manifest digest" in reason


def test_publisher_rechecks_qa_after_human_approval(state, configured, no_upload):
    digest = _grant(state)
    conn = db.get_conn()
    conn.execute("UPDATE videos SET render_qa_ok=0 WHERE id=?", (1,))
    conn.commit()
    conn.close()

    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None
    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "render QA/rights gate" in reason


def test_publisher_rechecks_rights_evidence_after_human_approval(state, configured, no_upload):
    digest = _grant(state)
    evidence = next((rights.ASSET_RIGHTS_ROOT / "evidence").glob("*.txt"))
    evidence.write_text("altered after review", encoding="utf-8")

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "publish rights recheck failed" in reason
    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None


def test_incomplete_qa_report_cannot_be_used_to_grant_approval(state, configured):
    conn = db.get_conn()
    row = conn.execute("SELECT render_qa_json FROM videos WHERE id=?", (1,)).fetchone()
    report = json.loads(row["render_qa_json"])
    report.pop("captions")
    conn.execute("UPDATE videos SET render_qa_json=? WHERE id=?", (json.dumps(report), 1))
    conn.commit()
    conn.close()

    ok, reason = approvals.grant(1, IDENTITY, TOKEN, approvals.file_hash(str(state)))
    assert ok is False
    assert "visible-caption pixel evidence" in reason


def test_legacy_declared_license_field_cannot_replace_rights_snapshot(state, configured):
    conn = db.get_conn()
    conn.execute("INSERT INTO assets (video_id, asset_type, license) VALUES (?, ?, ?)",
                 (1, "clip", "CC0 (declared)"))
    report = json.loads(conn.execute(
        "SELECT render_qa_json FROM videos WHERE id=?", (1,)
    ).fetchone()["render_qa_json"])
    report["rights"] = {"passed": True, "snapshot": []}
    conn.execute("UPDATE videos SET render_qa_json=? WHERE id=?", (json.dumps(report), 1))
    conn.commit()
    conn.close()

    ok, reason = approvals.grant(1, IDENTITY, TOKEN, approvals.file_hash(str(state)))
    assert ok is False
    assert "rights snapshot digest is invalid" in reason or "empty or malformed rights snapshot" in reason
