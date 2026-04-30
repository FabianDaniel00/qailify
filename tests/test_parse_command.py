"""Tests for scripts/parse_command.py — comment-body parsing + GH output."""

from __future__ import annotations

import pytest


@pytest.fixture
def parse_command(env):
    import importlib
    import sys

    if "parse_command" in sys.modules:
        return importlib.reload(sys.modules["parse_command"])
    import parse_command  # noqa: F401

    return sys.modules["parse_command"]


# ---- _parse -------------------------------------------------------------


@pytest.mark.parametrize(
    "body,expected",
    [
        ("@qailify plan", ("plan", "")),
        ("@qailify plan focus on a11y", ("plan", "focus on a11y")),
        ("@qailify[bot] plan focus on a11y", ("plan", "focus on a11y")),
        (
            "@qailify edit_plan tighten the keyboard checks",
            ("edit_plan", "tighten the keyboard checks"),
        ),
        ("@qailify review", ("review", "")),
        ("@QAILIFY review", ("review", "")),  # case-insensitive
        ("  @qailify  plan  guidance  ", ("plan", "guidance")),  # leading whitespace
        ("@qailify edit_plan", ("invalid", "")),  # no instructions
        ("@qailify foo", ("invalid", "")),  # unknown command (no args after)
        ("@qailify foo bar baz", ("invalid", "bar baz")),  # unknown command + tail
        ("@qailify", ("invalid", "")),  # bare trigger
        ("hello world", ("none", "")),  # no @qailify
        ("", ("none", "")),  # empty
    ],
)
def test_parse_variants(parse_command, body, expected):
    assert parse_command._parse(body) == expected


def test_parse_multiline_body(parse_command):
    body = "@qailify plan\n\nplease focus on the new chips"
    cmd, args = parse_command._parse(body)
    assert cmd == "plan"
    assert "please focus" in args


# ---- _trigger_line ------------------------------------------------------


def test_trigger_line_finds_first_match(parse_command):
    body = "Heads up team:\n@qailify review\nthanks"
    assert parse_command._trigger_line(body) == "@qailify review"


def test_trigger_line_strips_indent(parse_command):
    body = "    @qailify plan focus"
    assert parse_command._trigger_line(body) == "@qailify plan focus"


def test_trigger_line_case_insensitive(parse_command):
    assert parse_command._trigger_line("@QAILIFY review") == "@QAILIFY review"


def test_trigger_line_accepts_bot_suffix(parse_command):
    assert parse_command._trigger_line("@qailify[bot] review") == "@qailify[bot] review"


def test_trigger_line_no_match(parse_command):
    assert parse_command._trigger_line("nothing here") == ""


# ---- main() outputs -----------------------------------------------------


def test_main_writes_outputs(parse_command, env, tmp_path):
    out = tmp_path / "out"
    out.write_text("")
    env.setenv("GITHUB_OUTPUT", str(out))
    env.setenv("BODY", "@qailify plan focus on a11y")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("EFFORT", "high")
    parse_command.main()
    body = out.read_text()
    assert "command=plan" in body
    assert "args=focus on a11y" in body
    assert "trigger=@qailify plan focus on a11y" in body
    assert "commenter=alice" in body
    assert "pr_number=42" in body
    assert "effort=high" in body


def test_main_invalid_effort_falls_back_to_normal(parse_command, env, tmp_path, capsys):
    out = tmp_path / "out"
    out.write_text("")
    env.setenv("GITHUB_OUTPUT", str(out))
    env.setenv("BODY", "@qailify review")
    env.setenv("EFFORT", "extreme")
    parse_command.main()
    body = out.read_text()
    assert "effort=normal" in body
    assert "Invalid effort 'extreme'" in capsys.readouterr().err


def test_main_default_effort(parse_command, env, tmp_path):
    out = tmp_path / "out"
    out.write_text("")
    env.setenv("GITHUB_OUTPUT", str(out))
    env.setenv("BODY", "@qailify review")
    env.delenv("EFFORT", raising=False)
    parse_command.main()
    assert "effort=normal" in out.read_text()
