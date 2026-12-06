"""
Publishing must be impossible without a valid, specific, unexpired approval.

This is the regression suite for a hole found in review: approval used to be a
branch in run_pipeline(), so APPROVAL_REQUIRED=false fell straight through to
the YouTube upload, and PAUSE_PUBLISHING — which defaults to false — was the
only thing behind it. An environment variable was the entire approval
mechanism.

The tests below assert the structural property that replaced it: upload_short
consults the approvals table and no environment variable can substitute for a
row in it. The two env vars that used to decide this are set to their most
permissive values throughout, on purpose. If a future change reintroduces a
bypass, these fail rather than silently allowing publication.

No test contacts YouTube. The upload path is stubbed at the point where it
would build a client, so a refusal is proven by the stub never being reached.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest

from agent.modules import approvals, db, publish, rights
from agent.modules.qa import QA_REPORT_VERSION

IDENTITY = "operator@example.com"
TOKEN = "test-approval-token-not-a-real-secret"
OTHER_IDENTITY = "intruder@example.com"


# ─── fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture
def state(tmp_path, monkeypatch):
    """Isolated SQLite state, a rendered-file hash, and verified test rights."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "state" / "db.sqlite")
    rights_root = tmp_path / "rights"
    monkeypatch.setattr(rights, "ASSET_RIGHTS_ROOT", rights_root)
    video_file = tmp_path / "clip.mp4"
    video_file.write_bytes(b"pretend this is an mp4")

    def add_rights_asset(name: str, asset_type: str, data: bytes):
        asset = tmp_path / name
        asset.write_bytes(data)
        evidence = rights_root / "evidence" / f"{name}.txt"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text("Test-only rights evidence; no external media.", encoding="utf-8")
        asset_sha = hashlib.sha256(asset.read_bytes()).hexdigest()
        record = {
            "schema_version": 1,
            "subject": {"sha256": asset_sha, "asset_type": asset_type, "filename": name},
            "provenance": {"kind": "first_party", "reference": "file://test", "item_id": name, "creator": "M3 test"},
            "license": {
                "id": "test-only-permission", "uri": "file://test/license",
                "evidence_path": f"evidence/{name}.txt",
                "evidence_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
            },
            "permissions": {
                "actions": ["render", "platform_upload", "public_distribution"],
                "usage": "both", "attribution_required": False, "attribution_text": None,
            },
            "restrictions": ["test fixture only"],
            "verification": {
                "status": "verified", "verified_by": "M3 test", "verified_at": "2026-12-06T12:00:00+05:30",
                "method": "test-only fixture",
            },
        }
        records = rights_root / "records"
        records.mkdir(parents=True, exist_ok=True)
        (records / f"{asset_sha}.json").write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        return asset

    voice_asset = add_rights_asset("voice.mp3", "voice", b"synthetic approval-test voice")
    font_asset = add_rights_asset("font.ttf", "font", b"approval-test font bytes")
    snapshot = rights.check_assets(
        [{"path": voice_asset, "asset_type": "voice"}, {"path": font_asset, "asset_type": "font"}],
        action="render",
    )
    output_hash = approvals.file_hash(str(video_file))
    input_sha_by_type = {item["asset_type"]: item["subject_sha256"] for item in snapshot}
    caption_sha256 = hashlib.sha256(b"test WebVTT snapshot").hexdigest()
    qa_report = {
        "report_version": QA_REPORT_VERSION,
        "passed": True,
        "reason": None,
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
        "scene_contract": {"contract_version": "shorts-render-v1", "scene_count": 0, "sha256": "test-scene-plan-hash"},
        "render_inputs": {
            "audio_sha256": input_sha_by_type["voice"],
            "font_sha256": input_sha_by_type["font"],
            "scene_assets": [], "music_sha256": None,
            "captions_sha256": caption_sha256,
        },
        "rights": {
            "passed": True,
            "snapshot": snapshot,
            "snapshot_sha256": rights.canonical_json_sha256(snapshot),
        },
    }

    conn = db.get_conn()
    conn.execute(
        "INSERT INTO videos (id, title, render_path, render_qa_ok, render_qa_json, "
        "render_output_sha256, render_contract_version) VALUES (?, ?, ?, 1, ?, ?, ?)",
        (1, "A short about something", str(video_file), json.dumps(qa_report), output_hash, "shorts-render-v1"),
    )
    conn.commit()
    conn.close()
    return video_file


@pytest.fixture
def permissive_env(monkeypatch):
    """
    Every env var that historically could switch approval off, set permissively.

    This is the whole point of the suite: publication must stay blocked despite
    them. Kept as a named fixture so no test can quietly omit it.
    """
    monkeypatch.setenv("APPROVAL_REQUIRED", "false")
    monkeypatch.setenv("PAUSE_PUBLISHING", "false")


@pytest.fixture
def configured(monkeypatch):
    """An operator who is actually allowed to approve."""
    monkeypatch.setenv("SHORTS_APPROVER_ALLOWLIST", IDENTITY)
    monkeypatch.setenv("SHORTS_APPROVAL_TOKEN", TOKEN)


@pytest.fixture
def no_upload(monkeypatch):
    """
    Positive control on the YouTube boundary.

    Replaces the client builder with something that fails the test if reached,
    so "refused" means "never attempted" rather than "attempted and failed".
    """
    def boom(*_a, **_k):
        raise AssertionError("YouTube client was constructed — publishing was attempted")

    monkeypatch.setattr(publish, "_get_youtube_service", boom)
    # Belt and braces: the same guarantee if a future refactor moves the client
    # construction, by failing at the import site the upload actually uses.
    import sys
    from types import ModuleType

    fake_http = ModuleType("googleapiclient.http")
    fake_http.MediaFileUpload = boom
    fake_http.MediaIoBaseUpload = boom
    fake_googleapiclient = ModuleType("googleapiclient")
    fake_googleapiclient.__path__ = []
    fake_googleapiclient.http = fake_http
    monkeypatch.setitem(sys.modules, "googleapiclient", fake_googleapiclient)
    monkeypatch.setitem(sys.modules, "googleapiclient.http", fake_http)
    return boom


@pytest.fixture
def uploadable(monkeypatch):
    """
    A stand-in for googleapiclient.http, which is not installed here.

    Only used by the happy path, to prove the gate is passable. The refusal
    tests use no_upload instead and never get this far.
    """
    import sys
    from types import ModuleType

    fake_http = ModuleType("googleapiclient.http")
    fake_http.MediaFileUpload = lambda *a, **k: object()
    fake_http.MediaIoBaseUpload = lambda *a, **k: object()
    fake_googleapiclient = ModuleType("googleapiclient")
    fake_googleapiclient.__path__ = []
    fake_googleapiclient.http = fake_http
    monkeypatch.setitem(sys.modules, "googleapiclient", fake_googleapiclient)
    monkeypatch.setitem(sys.modules, "googleapiclient.http", fake_http)


@pytest.fixture
def sent(monkeypatch):
    """Records notifications, so refusals can be asserted as reported, not silent."""
    events: list[tuple[str, str]] = []
    monkeypatch.setattr(publish, "notify", lambda kind, msg, **_k: events.append((kind, msg)))
    return events


def _approve(video_id: int = 1, path: str | None = None, *, state_file) -> str:
    """Grant a real approval through the module's own grant path."""
    digest = approvals.file_hash(str(path or state_file))
    ok, reason = approvals.grant(video_id, IDENTITY, TOKEN, digest)
    assert ok, f"test setup could not grant approval: {reason}"
    return digest


# ─── the five cases called for in review ─────────────────────────────────────


def test_publishing_is_refused_when_approval_required_is_false(
        state, permissive_env, no_upload, sent):
    """APPROVAL_REQUIRED=false must not reach the upload. This was the hole."""
    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None
    assert any(kind == "UPLOAD_BLOCKED" for kind, _ in sent)


def test_publishing_is_refused_when_pause_publishing_is_false(
        state, permissive_env, configured, no_upload, sent):
    """
    PAUSE_PUBLISHING=false is not permission to publish.

    Even with an approver configured and no approval granted, the kill switch
    being off changes nothing.
    """
    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None
    assert any("no approval record" in msg for _, msg in sent)


def test_missing_approval_is_refused(state, configured, no_upload):
    allowed, reason = approvals.verify(1, approvals.file_hash(str(state)))
    assert allowed is False
    assert "no approval record" in reason


def test_expired_approval_is_refused(state, configured, no_upload):
    digest = _approve(state_file=state)
    # Move the stored expiry into the past rather than faking the clock:
    # approvals.time IS the time module, so patching it replaces the global and
    # recurses. Same comparison branch, no monkeypatching of stdlib.
    # Age both timestamps together. Moving only expires_at would make
    # granted_at > expires_at, which is a malformed record and trips the
    # consistency check instead — a real expired approval is well-formed.
    now = datetime.now(UTC)
    conn = db.get_conn()
    conn.execute(
        "UPDATE approvals SET granted_at=?, expires_at=? WHERE video_id=?",
        ((now - timedelta(hours=48)).isoformat(),
         (now - timedelta(hours=24)).isoformat(), 1),
    )
    conn.commit()
    conn.close()

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "expired" in reason
    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None


def test_approval_for_a_different_video_is_refused(state, configured, no_upload):
    _approve(video_id=1, state_file=state)

    allowed, reason = approvals.verify(2, approvals.file_hash(str(state)))
    assert allowed is False
    assert "no approval record" in reason


# ─── the rest of the fail-closed surface ─────────────────────────────────────


def test_granted_approval_allows_the_upload(state, configured, uploadable, monkeypatch):
    """The gate must be passable, or it proves nothing but that nothing works."""
    digest = _approve(state_file=state)

    allowed, reason = approvals.verify(1, digest)
    assert allowed is True
    assert IDENTITY in reason

    calls: list[dict] = []

    class _FakeVideos:
        def insert(self, **kw):
            calls.append(kw)
            return _FakeRequest()

    class _FakeRequest:
        def next_chunk(self):
            return None, {"id": "YTID123"}

    class _FakeSvc:
        def videos(self):
            return _FakeVideos()

    monkeypatch.setattr(publish, "_get_youtube_service", lambda: _FakeSvc())
    monkeypatch.setattr(publish.quota, "check", lambda _action: True)
    monkeypatch.setattr(publish.quota, "consume", lambda _action: None)

    yt_id = publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    )
    assert yt_id == "YTID123"
    assert len(calls) == 1


def test_revoked_approval_is_refused(state, configured, no_upload):
    digest = _approve(state_file=state)
    assert approvals.revoke(1) == 1

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "revoked" in reason


def test_rejection_does_not_authorise_publishing(state, configured, no_upload):
    digest = approvals.file_hash(str(state))
    ok, _ = approvals.grant(1, IDENTITY, TOKEN, digest, decision=approvals.REJECTED)
    assert ok

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "not approved" in reason


def test_changed_file_after_approval_is_refused(state, configured, no_upload, tmp_path):
    """An approval binds to bytes, not to a video_id."""
    _approve(state_file=state)
    state.write_bytes(b"a re-render that nobody approved")

    allowed, reason = approvals.verify(1, approvals.file_hash(str(state)))
    assert allowed is False
    assert "does not match the file" in reason


def test_unreadable_file_cannot_be_published(state, configured, no_upload, tmp_path):
    """A missing hash must not read as 'no constraint'."""
    _approve(state_file=state)
    missing = tmp_path / "gone.mp4"

    assert approvals.file_hash(str(missing)) == ""
    allowed, reason = approvals.verify(1, "")
    assert allowed is False
    assert "no content hash supplied" in reason


def test_latest_decision_wins(state, configured, no_upload):
    """A later rejection overrides an earlier approval, and vice versa."""
    digest = approvals.file_hash(str(state))
    approvals.grant(1, IDENTITY, TOKEN, digest)
    approvals.grant(1, IDENTITY, TOKEN, digest, decision=approvals.REJECTED)
    assert approvals.verify(1, digest)[0] is False

    approvals.grant(1, IDENTITY, TOKEN, digest)
    assert approvals.verify(1, digest)[0] is True


def test_unparseable_expiry_is_refused(state, configured, no_upload):
    _approve(state_file=state)
    conn = db.get_conn()
    conn.execute("UPDATE approvals SET expires_at=? WHERE video_id=?", ("not-a-date", 1))
    conn.commit()
    conn.close()

    assert approvals.verify(1, approvals.file_hash(str(state)))[0] is False


def test_granted_after_expiry_is_refused(state, configured, no_upload):
    """A row whose own timestamps contradict each other is not evidence."""
    digest = _approve(state_file=state)
    now = datetime.now(UTC)
    conn = db.get_conn()
    conn.execute(
        "UPDATE approvals SET granted_at=?, expires_at=? WHERE video_id=?",
        (now.isoformat(), (now - timedelta(hours=1)).isoformat(), 1),
    )
    conn.commit()
    conn.close()

    allowed, reason = approvals.verify(1, digest)
    assert allowed is False
    assert "inconsistent" in reason


def test_unreadable_approval_store_is_refused(state, configured, no_upload, monkeypatch):
    def explode():
        raise RuntimeError("state store unreachable")

    monkeypatch.setattr(db, "get_conn", explode)
    allowed, reason = approvals.verify(1, "anyhash")
    assert allowed is False
    assert "refusing" in reason


# ─── granting is itself gated ────────────────────────────────────────────────


def test_nothing_can_be_approved_without_an_allowlist(state):
    """The default configuration: no approvers, so no approvals, so no publishing."""
    ok, reason = approvals.grant(1, IDENTITY, TOKEN, "deadbeef")
    assert ok is False
    assert "no approvers are configured" in reason


def test_nothing_can_be_approved_without_a_token(state, monkeypatch):
    monkeypatch.setenv("SHORTS_APPROVER_ALLOWLIST", IDENTITY)
    ok, reason = approvals.grant(1, IDENTITY, TOKEN, "deadbeef")
    assert ok is False
    assert "no approval token is configured" in reason


def test_identity_off_the_allowlist_is_refused(state, configured):
    ok, reason = approvals.grant(1, OTHER_IDENTITY, TOKEN, "deadbeef")
    assert ok is False
    assert "not permitted to approve" in reason
    # The allowlist itself must not be disclosed in the refusal.
    assert IDENTITY not in reason


def test_blank_identity_is_refused(state, configured):
    assert approvals.grant(1, "   ", TOKEN, "deadbeef")[0] is False


def test_wrong_token_is_refused(state, configured):
    ok, reason = approvals.grant(1, IDENTITY, "wrong-token", "deadbeef")
    assert ok is False
    assert "token rejected" in reason


def test_empty_token_is_refused(state, configured):
    assert approvals.grant(1, IDENTITY, "", "deadbeef")[0] is False


def test_approval_without_a_content_hash_is_refused(state, configured):
    ok, reason = approvals.grant(1, IDENTITY, TOKEN, "")
    assert ok is False
    assert "content hash" in reason


def test_revoke_on_an_unapproved_video_is_a_no_op(state, configured):
    assert approvals.revoke(1) == 0


# ─── configuration cannot become a bypass ────────────────────────────────────


def test_ttl_is_clamped_so_it_cannot_become_permanent(monkeypatch):
    monkeypatch.setenv("SHORTS_APPROVAL_TTL_S", str(10 * 365 * 24 * 3600))
    assert approvals.ttl_seconds() == approvals.MAX_TTL_S

    monkeypatch.setenv("SHORTS_APPROVAL_TTL_S", "0")
    assert approvals.ttl_seconds() == 60


def test_verify_consults_no_env_var_that_could_disable_it(
        state, monkeypatch, no_upload):
    """
    Set every plausible switch to its most permissive value at once.

    If a future change lets an env var satisfy the approval requirement, this
    is what catches it.
    """
    for name in ("APPROVAL_REQUIRED", "PAUSE_PUBLISHING", "SHORTS_SKIP_APPROVAL",
                 "SHORTS_APPROVAL_OPTIONAL", "SHORTS_AUTO_APPROVE",
                 "SHORTS_TELEGRAM_VIDEO_ENABLED"):
        monkeypatch.setenv(name, "true")

    allowed, reason = approvals.verify(1, approvals.file_hash(str(state)))
    assert allowed is False
    assert "no approval record" in reason


def test_approval_check_precedes_the_idempotency_shortcut(
        state, configured, no_upload, sent, monkeypatch):
    """
    An already-uploaded video is still refused once its approval lapses.

    The order matters: returning the cached yt_video_id would let the caller
    mark the run 'done' and report success for a video whose approval was
    withdrawn.
    """
    conn = db.get_conn()
    conn.execute("UPDATE videos SET yt_video_id=? WHERE id=?", ("OLD_YT_ID", 1))
    conn.commit()
    conn.close()

    assert publish.upload_short(
        video_id=1, video_path=str(state), title="t", description="d", tags=[]
    ) is None
    assert any(kind == "UPLOAD_BLOCKED" for kind, _ in sent)


def test_file_hash_is_stable_and_content_sensitive(state, tmp_path):
    digest = approvals.file_hash(str(state))
    assert len(digest) == 64
    assert digest == approvals.file_hash(str(state))
    assert digest == hashlib.sha256(b"pretend this is an mp4").hexdigest()

    other = tmp_path / "other.mp4"
    other.write_bytes(b"different bytes")
    assert approvals.file_hash(str(other)) != digest


def test_approvals_table_exists_in_both_dialects(tmp_path, monkeypatch):
    from agent.modules import db_pg

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "db.sqlite")
    conn = db.get_conn()
    try:
        names = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    finally:
        conn.close()
    assert "approvals" in names
    assert "approvals" in db_pg.EXPECTED_TABLES
    assert "shorts.approvals" in db_pg.SCHEMA_DDL


# ─── preflight must not hide the publishing state behind READY ───────────────


def _preflight_approval():
    """The publish_approval section of a preflight run."""
    import importlib
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    preflight = importlib.import_module("preflight")
    return preflight._check_publish_approval()


def test_preflight_reports_that_nothing_can_be_published_by_default():
    """
    The default configuration must say so plainly.

    "RESULT: READY" otherwise reads as "ready to publish". The pipeline can
    research, script, render and pass QA while publication stays impossible,
    and an operator should be able to see that without reading the code.
    """
    report = _preflight_approval()
    assert report["can_grant"] is False
    assert report["approvers"] == 0
    assert report["token_configured"] is False
    assert "nothing can be published" in report["note"]


def test_preflight_reports_a_partially_configured_allowlist(monkeypatch):
    """Half a configuration is still no configuration."""
    monkeypatch.setenv("SHORTS_APPROVER_ALLOWLIST", IDENTITY)
    report = _preflight_approval()
    assert report["can_grant"] is False
    assert report["approvers"] == 1
    assert "SHORTS_APPROVAL_TOKEN" in report["note"]


def test_preflight_reports_a_fully_configured_approver(monkeypatch):
    monkeypatch.setenv("SHORTS_APPROVER_ALLOWLIST", f"{IDENTITY}, second@example.com")
    monkeypatch.setenv("SHORTS_APPROVAL_TOKEN", TOKEN)
    report = _preflight_approval()
    assert report["can_grant"] is True
    assert report["approvers"] == 2
    assert "approve_video.py" in report["note"]


def test_approval_readiness_never_blocks_preflight(monkeypatch):
    """
    It must stay informational.

    Making it blocking would fail CI on the default configuration, where no
    approvers are set — which is the intended safe state, not a fault.
    """
    import importlib
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    preflight = importlib.import_module("preflight")

    report = preflight.run()
    assert "publish_approval" in report
    assert report["publish_approval"]["can_grant"] is False
    for item in report["blocking"]:
        assert "approval" not in item.lower()


# ─── a refused publish must not be recorded as a successful run ──────────────


def test_refused_publish_is_not_recorded_as_done(monkeypatch, tmp_path):
    """
    The pipeline used to mark the run 'done' with yt_id=None.

    upload_short() correctly refused and returned None, but run_pipeline fell
    straight through to UPDATE runs SET status='done'. A run that produced a
    video nobody approved therefore read as a success — the same misreporting
    the approval gate fixed, inverted.

    This drives the real run_pipeline() end to end with every stage stubbed to
    succeed, so it exercises the shipped code path rather than a copy of it.
    """
    import sys
    from types import ModuleType

    from agent import main as agent_main
    from agent.modules import assets, db, notify, qa, render, tts

    # Keep this pipeline test offline and independent of optional provider SDKs.
    research = ModuleType("agent.modules.research")
    strategy = ModuleType("agent.modules.strategy")
    script_mod = ModuleType("agent.modules.script")
    research.run_research = None
    strategy.run_strategy = None
    script_mod.run_script = None
    monkeypatch.setitem(sys.modules, "agent.modules.research", research)
    monkeypatch.setitem(sys.modules, "agent.modules.strategy", strategy)
    monkeypatch.setitem(sys.modules, "agent.modules.script", script_mod)

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "db.sqlite")
    recorded: list[tuple[str, tuple]] = []

    class _Conn:
        lastrowid = 7

        def execute(self, sql, params=()):
            recorded.append((sql, params))
            return self

        def commit(self):
            pass

        def close(self):
            pass

        def fetchone(self):
            return None

    monkeypatch.setattr(db, "get_conn", lambda: _Conn())

    # Every stage succeeds, so the pipeline reaches the publish step.
    monkeypatch.setattr(research, "run_research", lambda: {"topics": ["x"]})
    monkeypatch.setattr(strategy, "run_strategy", lambda _r: {"idea": "an idea"})
    monkeypatch.setattr(script_mod, "run_script",
                        lambda _i: {"video_id": 42, "title": "T", "description": "D",
                                    "script": "S", "tags": ["a"], "scene_list": []})
    monkeypatch.setattr(tts, "generate_voiceover",
                        lambda *a, **k: {"audio_path": str(tmp_path / "v.mp3"),
                                         "duration": 30.0})
    monkeypatch.setattr(assets, "fetch_stock_clips", lambda *a, **k: [])
    monkeypatch.setattr(assets, "pick_music", lambda *a, **k: None)
    rendered_file = tmp_path / "clip.mp4"
    rendered_file.write_bytes(b"test render bytes")
    monkeypatch.setattr(render, "render_short",
                        lambda *a, **k: {"video_path": str(rendered_file),
                                         "render_contract_version": "shorts-render-v1",
                                         "duration": 30.0})
    monkeypatch.setattr(qa, "check_render", lambda info: {
        "passed": True, "reason": None,
        "output_sha256": approvals.file_hash(info["video_path"]),
    })

    # The refusal under test: publishing is attempted and denied.
    refused: dict = {}

    def _refuse(**kwargs):
        refused.update(kwargs)

    monkeypatch.setattr(publish, "upload_short", _refuse)

    calls: list[str] = []
    monkeypatch.setattr(notify, "notify",
                        lambda kind, *_a, **_k: calls.append(kind))

    # No approval configured, so the real upload_short would refuse. Stubbed
    # above to the same effect; the assertion below is on what gets recorded.
    monkeypatch.setenv("APPROVAL_REQUIRED", "false")

    agent_main.run_pipeline()  # must not raise, must not exit

    assert refused, "upload_short was never attempted"
    assert refused["video_id"] == 42

    updates = [(sql, params) for sql, params in recorded if "UPDATE runs" in sql]
    assert updates, "the run was never finalised"

    final_sql, final_params = updates[-1]
    assert "'blocked'" in final_sql, (
        f"a refused publish was recorded as something other than blocked: {final_sql}"
    )
    assert "'done'" not in final_sql
    assert "refused" in str(final_params[1]).lower()

    # The operator must be told, not left to find it in the runs table.
    assert "PIPELINE_BLOCKED" in calls
    # And nothing may be routed to Telegram for manual scheduling.
    assert "RENDER_DONE" not in calls


def test_pipeline_source_marks_a_refused_publish_blocked_not_done():
    """
    Guard the source itself.

    The behavioural test above can only exercise the branch in isolation; this
    pins the actual code path in run_pipeline so the misreporting cannot be
    reintroduced without a test failing.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "agent" / "main.py").read_text()

    # The refusal branch must set blocked, and must come before the done update.
    blocked_at = src.find("status='blocked', finished_at=?")
    done_at = src.find("UPDATE runs SET status='done'")
    assert blocked_at != -1, "no blocked update in run_pipeline"
    assert done_at != -1, "no done update in run_pipeline"
    assert blocked_at < done_at, "blocked branch must precede the done branch"

    # The done update must be unreachable when yt_id is falsy.
    assert "if not yt_id:" in src
    assert "return" in src[blocked_at:done_at], "refusal branch must return"


def test_pipeline_no_longer_routes_a_refusal_to_telegram():
    """
    The old fallback sent the MP4 to Telegram for manual scheduling.

    Telegram delivery is permanently disabled, so that call could never reach
    anyone — keeping it would mean routing around a missing approval mechanism
    rather than respecting it. It is no longer called from the pipeline.
    """
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "agent" / "main.py").read_text()

    assert "send_for_manual_review(" not in src.replace(
        "# The previous fallback here was send_for_manual_review(), which", "")
    assert "from agent.modules.publish import upload_short, send_for_manual_review" not in src


def test_missing_approvals_table_fails_closed(monkeypatch, tmp_path):
    """
    The live PostgreSQL instance has 7 tables and no `approvals` — the schema
    migration predates this table, and the Postgres path does not auto-migrate
    on connect the way SQLite does.

    So switching DB_BACKEND=postgres today would query a table that is not
    there. That must refuse publication, not allow it. Verified against a real
    missing table rather than a stubbed exception.
    """
    import sqlite3

    bare = tmp_path / "bare.sqlite"
    conn = sqlite3.connect(bare)
    conn.execute("CREATE TABLE videos (id INTEGER PRIMARY KEY, render_path TEXT)")
    conn.commit()
    conn.close()

    class _Bare:
        """A connection to a database with no approvals table."""

        row_factory = None

        def __init__(self):
            self._c = sqlite3.connect(bare)
            self._c.row_factory = sqlite3.Row

        def execute(self, sql, params=()):
            return self._c.execute(sql, params)

        def commit(self):
            self._c.commit()

        def close(self):
            self._c.close()

    from agent.modules import db as db_mod

    monkeypatch.setattr(db_mod, "get_conn", lambda: _Bare())

    allowed, reason = approvals.verify(1, "anyhash")
    assert allowed is False, "a missing approvals table allowed publication"
    assert "refusing" in reason


def test_upload_streams_the_same_hashed_snapshot_after_source_path_changes(
    state, configured, monkeypatch
):
    """A path replacement after verification cannot change uploaded bytes."""
    import sys
    from types import ModuleType

    original_bytes = state.read_bytes()
    approved_hash = _approve(state_file=state)
    verified_hashes = []
    real_verify = approvals.verify

    def capture_verification(video_id, content_hash=""):
        verified_hashes.append(content_hash)
        return real_verify(video_id, content_hash)

    monkeypatch.setattr(approvals, "verify", capture_verification)
    monkeypatch.setenv("PAUSE_PUBLISHING", "false")
    monkeypatch.setattr(publish.quota, "check", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(publish.quota, "consume", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(publish, "notify", lambda *_args, **_kwargs: None)

    uploaded_payloads = []

    class _FakeMedia:
        def __init__(self, stream):
            self.stream = stream

    fake_http = ModuleType("googleapiclient.http")
    fake_http.MediaIoBaseUpload = lambda stream, **_kwargs: _FakeMedia(stream)
    # Keep the regression meaningful if the implementation regresses to reopening
    # the path through MediaFileUpload after the approval check.
    fake_http.MediaFileUpload = lambda path, **_kwargs: _FakeMedia(BytesIO(Path(path).read_bytes()))
    fake_googleapiclient = ModuleType("googleapiclient")
    fake_googleapiclient.__path__ = []
    fake_googleapiclient.http = fake_http
    monkeypatch.setitem(sys.modules, "googleapiclient", fake_googleapiclient)
    monkeypatch.setitem(sys.modules, "googleapiclient.http", fake_http)

    class _Request:
        def __init__(self, media):
            self.media = media

        def next_chunk(self):
            self.media.stream.seek(0)
            uploaded_payloads.append(self.media.stream.read())
            self.media.stream.close()
            return None, {"id": "yt-snapshot-test"}

    class _Videos:
        def insert(self, *, media_body, **_kwargs):
            return _Request(media_body)

    class _Service:
        def videos(self):
            return _Videos()

    def replace_source_after_gate():
        # This runs after approvals.verify(), in the gap where the former code
        # reopened video_path for MediaFileUpload.
        state.write_bytes(b"replacement bytes after approval verification")
        return _Service()

    monkeypatch.setattr(publish, "_get_youtube_service", replace_source_after_gate)

    result = publish.upload_short(
        video_id=1,
        video_path=str(state),
        title="test",
        description="test",
        tags=[],
    )

    assert result == "yt-snapshot-test"
    assert verified_hashes == [approved_hash]
    assert uploaded_payloads == [original_bytes]
    assert state.read_bytes() != original_bytes
