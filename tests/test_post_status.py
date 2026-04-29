"""Tests for scripts/post_status.py — sweep stale + post/reuse status comment."""

from __future__ import annotations

import importlib
import sys

import pytest


@pytest.fixture
def ps(env, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ENV", str(tmp_path / "gh_env"))
    (tmp_path / "gh_env").write_text("")
    if "post_status" in sys.modules:
        module = importlib.reload(sys.modules["post_status"])
    else:
        import post_status  # noqa: F401

        module = sys.modules["post_status"]
    monkeypatch.setattr(module, "current_cumulative_cost", lambda pr: 0.0)
    return module


def test_post_status_plan_creates_new_comment(ps, env, monkeypatch):
    env.setenv("COMMAND", "plan")
    env.setenv("PR_NUMBER", "42")
    swept = []
    monkeypatch.setattr(ps, "sweep_stale_response_comments", lambda pr: swept.append(pr))
    monkeypatch.setattr(ps, "find_comment_by_marker", lambda pr, m: "")
    posts = []
    monkeypatch.setattr(ps, "post_comment", lambda pr, b: posts.append((pr, b)) or "555")
    monkeypatch.setattr(ps, "patch_comment", lambda c, b: pytest.fail("should post fresh"))
    ps.main()
    assert swept == ["42"]
    assert posts[0][0] == "42"
    assert "<!-- qailify:status:v1 -->" in posts[0][1]
    assert "QAIlify is working on your plan" in posts[0][1]
    assert "Total API cost on this PR: $0.0000" in posts[0][1]
    assert "<img" not in posts[0][1]
    assert "raw.githubusercontent.com" not in posts[0][1]


def test_post_status_review_reuses_existing(ps, env, monkeypatch):
    """Review comments are reused (patched in place) to avoid stacking."""
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(ps, "sweep_stale_response_comments", lambda pr: None)
    monkeypatch.setattr(ps, "find_comment_by_marker", lambda pr, m: "777")
    monkeypatch.setattr(ps, "current_cumulative_cost", lambda pr: 1.23)
    patches = []
    monkeypatch.setattr(ps, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(ps, "post_comment", lambda *a, **kw: pytest.fail("should patch"))
    ps.main()
    assert patches[0][0] == "777"
    assert "<!-- qailify:review:v1 -->" in patches[0][1]
    assert "Total API cost on this PR: $1.2300" in patches[0][1]


def test_post_status_review_creates_when_none_exists(ps, env, monkeypatch):
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(ps, "sweep_stale_response_comments", lambda pr: None)
    monkeypatch.setattr(ps, "find_comment_by_marker", lambda pr, m: "")
    posts = []
    monkeypatch.setattr(ps, "post_comment", lambda pr, b: posts.append((pr, b)) or "999")
    ps.main()
    assert posts[0][0] == "42"
    assert "<!-- qailify:review:v1 -->" in posts[0][1]


def test_post_status_writes_comment_id_and_start_time(ps, env, monkeypatch, tmp_path):
    env.setenv("COMMAND", "plan")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(ps, "sweep_stale_response_comments", lambda pr: None)
    monkeypatch.setattr(ps, "find_comment_by_marker", lambda pr, m: "")
    monkeypatch.setattr(ps, "post_comment", lambda pr, b: "1234")
    ps.main()
    out = (tmp_path / "gh_env").read_text()
    assert "QAILIFY_STATUS_COMMENT_ID=1234" in out
    assert "QAILIFY_START_TIME=" in out


def test_post_status_edit_plan_uses_status_marker(ps, env, monkeypatch):
    env.setenv("COMMAND", "edit_plan")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(ps, "sweep_stale_response_comments", lambda pr: None)
    monkeypatch.setattr(
        ps, "find_comment_by_marker", lambda pr, m: pytest.fail("don't reuse for non-review")
    )
    posts = []
    monkeypatch.setattr(ps, "post_comment", lambda pr, b: posts.append((pr, b)) or "1")
    ps.main()
    assert "<!-- qailify:status:v1 -->" in posts[0][1]
    assert "<!-- qailify:review:v1 -->" not in posts[0][1]
