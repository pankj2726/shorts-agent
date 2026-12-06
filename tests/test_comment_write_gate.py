"""Public comment writes stay closed until an owner-authorized workflow exists."""
from __future__ import annotations

from pathlib import Path

import pytest

from agent.modules import comments


@pytest.fixture
def comment():
    return {
        "comment_id": "comment-test-1",
        "author": "public-test-user",
        "text": "A harmless test comment",
        "reply_count": 0,
        "yt_video_id": "video-test-1",
    }


class _NoPublicWrites:
    def comments(self):
        pytest.fail("comment write API was called while the write gate is closed")


def _prepare(monkeypatch, result, saved):
    monkeypatch.setattr(comments, "_already_replied", lambda _cid: False)
    monkeypatch.setattr(comments, "_user_reply_count", lambda *_args: 0)
    monkeypatch.setattr(comments.llm, "complete_json", lambda *_args, **_kwargs: result)
    monkeypatch.setattr(
        comments,
        "_save_comment",
        lambda *args, **kwargs: saved.append((args, kwargs)),
    )


def test_comment_workflow_is_always_draft_only():
    assert comments.PUBLIC_COMMENT_ACTIONS_ENABLED is False
    assert comments._in_draft_mode() is True


def test_reply_is_saved_as_local_draft_even_if_caller_requests_live_mode(monkeypatch, comment):
    saved = []
    updates = []
    _prepare(
        monkeypatch,
        {"action": "reply", "category": "question", "reply": "A local draft."},
        saved,
    )

    class _Conn:
        def execute(self, sql, params=()):
            updates.append((sql, params))
            return self

        def commit(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(comments.db, "get_conn", lambda: _Conn())
    quota_calls = []
    monkeypatch.setattr(comments.quota, "check", lambda *a, **k: quota_calls.append((a, k)))

    result = comments._process_comment(
        _NoPublicWrites(), comment, comment["yt_video_id"], draft_mode=False
    )

    assert result == "skipped"
    assert len(saved) == 1
    assert updates == [
        ("UPDATE comments SET reply_text=? WHERE comment_id=?", ("A local draft.", comment["comment_id"]))
    ]
    assert quota_calls == []


@pytest.mark.parametrize("action", ["hold", "reject"])
def test_model_moderation_decision_is_local_only(monkeypatch, comment, action):
    saved = []
    _prepare(
        monkeypatch,
        {"action": action, "category": "spam", "reply": None},
        saved,
    )

    result = comments._process_comment(
        _NoPublicWrites(), comment, comment["yt_video_id"], draft_mode=False
    )

    assert result == "flagged"
    assert len(saved) == 1
    assert saved[0][1]["flagged"] is True


def test_disabled_comment_workflow_has_no_schedule_or_credentials():
    workflow = (
        Path(__file__).resolve().parent.parent
        / ".github"
        / "workflows"
        / "engage.yml"
    ).read_text(encoding="utf-8")
    assert "schedule:" not in workflow
    assert "secrets." not in workflow
    assert "workflow_dispatch:" in workflow
    assert "disabled pending owner authorization" in workflow
