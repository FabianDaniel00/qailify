"""Tests for scripts/post_invalid.py — unknown-command response."""

from __future__ import annotations

import importlib
import sys

import pytest


@pytest.fixture
def pi(env):
    if "post_invalid" in sys.modules:
        return importlib.reload(sys.modules["post_invalid"])
    import post_invalid  # noqa: F401
    return sys.modules["post_invalid"]


def test_post_invalid_sweeps_then_posts(pi, env, monkeypatch):
    env.setenv("PR_NUMBER", "42")
    env.setenv("COMMENTER", "alice")
    swept = []
    monkeypatch.setattr(pi, "sweep_stale_response_comments",
                        lambda pr: swept.append(pr))
    posts = []
    monkeypatch.setattr(pi, "post_comment", lambda pr, b: posts.append((pr, b)) or "1")
    pi.main()
    assert swept == ["42"]
    assert "@alice" in posts[0][1]
    assert "<!-- qailify:invalid:v1 -->" in posts[0][1]
    assert "Available commands" in posts[0][1]


def test_post_invalid_help_lists_three_commands(pi):
    assert "@qailify plan" in pi.HELP
    assert "@qailify edit_plan" in pi.HELP
    assert "@qailify review" in pi.HELP
