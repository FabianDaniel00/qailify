"""Tests for scripts/preflight.py — short-circuit when no plan exists."""

from __future__ import annotations

import importlib
import sys

import pytest


@pytest.fixture
def pf(env, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    (tmp_path / "out").write_text("")
    if "preflight" in sys.modules:
        return importlib.reload(sys.modules["preflight"])
    import preflight  # noqa: F401
    return sys.modules["preflight"]


def test_preflight_proceeds_when_plan_exists(pf, env, monkeypatch, tmp_path):
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("COMMENTER", "alice")
    monkeypatch.setattr(pf, "find_comment_by_marker", lambda pr, m, **kw: "555")
    monkeypatch.setattr(pf, "post_comment", lambda *a: pytest.fail("should not post"))
    pf.main()
    assert "skip=false" in (tmp_path / "out").read_text()


def test_preflight_short_circuits_when_no_plan(pf, env, monkeypatch, tmp_path):
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("COMMENTER", "alice")
    monkeypatch.setattr(pf, "find_comment_by_marker", lambda pr, m, **kw: "")
    swept = []
    monkeypatch.setattr(pf, "sweep_stale_response_comments",
                        lambda pr: swept.append(pr))
    posts = []
    monkeypatch.setattr(pf, "post_comment", lambda pr, b: posts.append((pr, b)) or "1")
    pf.main()
    assert swept == ["42"]
    assert "<!-- qailify:no-plan:v1 -->" in posts[0][1]
    assert "@alice" in posts[0][1]
    assert "@qailify review" in posts[0][1]
    assert "skip=true" in (tmp_path / "out").read_text()


def test_preflight_edit_plan_short_circuit(pf, env, monkeypatch, tmp_path):
    env.setenv("COMMAND", "edit_plan")
    env.setenv("PR_NUMBER", "42")
    env.setenv("COMMENTER", "bob")
    monkeypatch.setattr(pf, "find_comment_by_marker", lambda pr, m, **kw: "")
    monkeypatch.setattr(pf, "sweep_stale_response_comments", lambda pr: None)
    posts = []
    monkeypatch.setattr(pf, "post_comment", lambda pr, b: posts.append((pr, b)) or "1")
    pf.main()
    assert "@qailify edit_plan" in posts[0][1]
