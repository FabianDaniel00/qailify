"""Tests for scripts/common.py — the marker/footer/cost helpers."""

from __future__ import annotations

import json
import os
import subprocess
import time

import pytest


def _set_cost_file(tmp_path, payload):
    (tmp_path / "claude-execution-output.json").write_text(json.dumps(payload))


# ---- env passthroughs ----------------------------------------------------


def test_repo(common_module):
    assert common_module.repo() == "FabianDaniel00/qailify"


def test_run_id(common_module):
    assert common_module.run_id() == "12345"


def test_run_url(common_module):
    assert common_module.run_url() == (
        "https://github.com/FabianDaniel00/qailify/actions/runs/12345"
    )


def test_run_id_default_when_unset(common_module, env):
    env.delenv("GITHUB_RUN_ID", raising=False)
    assert common_module.run_id() == ""


# ---- elapsed_str --------------------------------------------------------


def test_elapsed_str_unset(common_module):
    assert common_module.elapsed_str() == ""


def test_elapsed_str_under_minute(common_module, env):
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 30))
    assert common_module.elapsed_str() == "30s"


def test_elapsed_str_at_minute_boundary(common_module, env):
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 60))
    assert common_module.elapsed_str() == "1m 0s"


def test_elapsed_str_over_minute(common_module, env):
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 125))
    assert common_module.elapsed_str() == "2m 5s"


# ---- _read_cost_usd / cost_usd / cost_str -------------------------------


def test_cost_usd_no_file(common_module):
    assert common_module.cost_usd() == 0.0


def test_cost_usd_unparseable(common_module, tmp_path):
    (tmp_path / "claude-execution-output.json").write_text("{not json")
    assert common_module.cost_usd() == 0.0


def test_cost_usd_list_with_cost_usd(common_module, tmp_path):
    _set_cost_file(tmp_path, [{"cost_usd": 0.05}, {"cost_usd": 0.10}])
    assert common_module.cost_usd() == pytest.approx(0.15)


def test_cost_usd_list_falls_back_to_total(common_module, tmp_path):
    _set_cost_file(
        tmp_path,
        [
            {"role": "system"},
            {"role": "result", "total_cost_usd": 0.42},
        ],
    )
    assert common_module.cost_usd() == 0.42


def test_cost_usd_dict_total(common_module, tmp_path):
    _set_cost_file(tmp_path, {"total_cost_usd": 0.99})
    assert common_module.cost_usd() == 0.99


def test_cost_usd_dict_cost_usd(common_module, tmp_path):
    _set_cost_file(tmp_path, {"cost_usd": 0.5})
    assert common_module.cost_usd() == 0.5


def test_cost_usd_cached(common_module, tmp_path):
    _set_cost_file(tmp_path, [{"cost_usd": 0.10}])
    assert common_module.cost_usd() == 0.10
    # mutate underlying file — cached value should still come back
    _set_cost_file(tmp_path, [{"cost_usd": 0.99}])
    assert common_module.cost_usd() == 0.10


def test_cost_str_format(common_module, tmp_path):
    _set_cost_file(tmp_path, [{"cost_usd": 0.1234}])
    assert common_module.cost_str() == "$0.1234"


def test_cost_str_zero(common_module):
    assert common_module.cost_str() == ""


def test_total_cost_format_and_display_rules(common_module):
    assert common_module.total_cost_str(0.0) == "$0.0000"
    assert common_module.total_cost_part(0.0) == ""
    assert common_module.total_cost_part(1.23456) == "Total API cost on this PR: $1.2346"
    assert common_module.total_cost_part(0.12, current_usd=0.12) == ""


# ---- trigger_str --------------------------------------------------------


def test_trigger_str_full(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")
    assert common_module.trigger_str() == "Triggered by @alice: `@qailify review`"


def test_trigger_str_only_commenter(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    assert common_module.trigger_str() == "Triggered by @alice"


def test_trigger_str_only_trigger(common_module, env):
    env.setenv("QAILIFY_TRIGGER", "@qailify plan")
    assert common_module.trigger_str() == "`@qailify plan`"


def test_trigger_str_empty(common_module):
    assert common_module.trigger_str() == ""


def test_trigger_str_strips_backticks(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify edit_plan `keep this`")
    out = common_module.trigger_str()
    # Inner backticks would break the outer code-span rendering, so they're
    # stripped from the embedded trigger.
    assert "`@qailify edit_plan keep this`" in out
    assert out.count("`") == 2


# ---- footer_block -------------------------------------------------------


def test_footer_block_empty(common_module):
    assert common_module.footer_block() == ""


def test_footer_block_trigger_only_when_no_runtime(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify plan")
    out = common_module.footer_block(include_runtime=False)
    assert out.startswith("\n\n---\n_")
    assert "Triggered by @alice" in out
    assert "Generated in" not in out
    assert "API cost" not in out


def test_footer_block_with_runtime_and_total(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 65))
    _set_cost_file(tmp_path, [{"cost_usd": 0.12}])
    out = common_module.footer_block(total_usd=0.42)
    assert "Triggered by @alice: `@qailify review`" in out
    assert "Generated in 1m 5s" in out
    assert "API cost: $0.1200" in out
    assert "Total API cost on this PR: $0.4200" in out
    assert "API cost: $0.1200_\n_Total API cost on this PR: $0.4200" in out


def test_footer_block_omits_total_matching_runtime_api_cost(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")
    _set_cost_file(tmp_path, [{"cost_usd": 0.12}])
    out = common_module.footer_block(total_usd=0.12)
    assert "API cost: $0.1200" in out
    assert "Total API cost" not in out


def test_footer_block_total_shown_when_runtime_off(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    out = common_module.footer_block(include_runtime=False, total_usd=10)
    assert "Generated in" not in out
    assert "API cost:" not in out
    assert "Total API cost on this PR: $10.0000" in out
    assert out.endswith("_Total API cost on this PR: $10.0000_")


def test_footer_block_zero_total_omitted_when_requested(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    out = common_module.footer_block(include_runtime=False, total_usd=0.0)
    assert "Total API cost" not in out


def test_footer_block_total_omitted_by_default(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "alice")
    out = common_module.footer_block(include_runtime=False)
    assert "Total API cost" not in out


# ---- Linear mention conversion -----------------------------------------


def test_redact_sensitive_text_removes_password_values(common_module, env):
    env.setenv(
        "QAILIFY_APP_LOGIN_PROMPT",
        "Sign in with email demo@qailify.dev and password qailify-demo.",
    )
    out = common_module.redact_sensitive_text(
        "Use password qailify-demo. Retried with qailify-demo. username/password and steps."
    )
    assert "qailify-demo" not in out
    assert "password [redacted]" in out
    assert "username/password and steps" in out


def test_redact_sensitive_text_handles_quoted_password(common_module):
    out = common_module.redact_sensitive_text(
        'Login password: "secret123"; {"password": "json-secret"}; keep password-like text.'
    )
    assert "secret123" not in out
    assert "json-secret" not in out
    assert 'password: "[redacted]"' in out
    assert '"password": "[redacted]"' in out
    assert "password-like text" in out


def test_gh_input_json_redacts_password(common_module, env):
    env.setenv("QAILIFY_APP_LOGIN_PROMPT", "password qailify-demo")
    path = common_module._gh_input_json("Result used password qailify-demo.")
    try:
        with open(path) as f:
            data = json.load(f)
        assert "qailify-demo" not in data["body"]
        assert "[redacted]" in data["body"]
    finally:
        os.unlink(path)


def test_linearize_github_mentions_replaces_known_users(common_module):
    context = {
        "linear": {
            "mention_map": {
                "alice": "https://linear.app/acme/profiles/alice",
            }
        }
    }
    out = common_module.linearize_github_mentions("Thanks @alice and @bob", context)
    assert "https://linear.app/acme/profiles/alice" in out
    assert "@bob" in out


def test_linearize_github_mentions_keeps_qailify_trigger(common_module):
    context = {"linear": {"mention_map": {"qailify": "https://linear.app/acme/profiles/q"}}}
    assert common_module.linearize_github_mentions("@qailify review", context) == "@qailify review"


# ---- plan_footer_block --------------------------------------------------


def test_plan_footer_block_empty_when_nothing_known(common_module):
    assert common_module.plan_footer_block() == ""


def test_plan_footer_block_includes_marker(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify plan")
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 30))
    _set_cost_file(tmp_path, [{"cost_usd": 0.05}])
    out = common_module.plan_footer_block()
    assert common_module.PLAN_FOOTER_MARKER in out
    assert out.startswith("\n\n---\n")
    assert "Triggered by @alice" in out
    assert "$0.0500" in out


# ---- plan_edit_entry ----------------------------------------------------


def test_plan_edit_entry_full(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "bob")
    env.setenv("QAILIFY_TRIGGER", "@qailify edit_plan tighten")
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 90))
    _set_cost_file(tmp_path, [{"cost_usd": 0.04}])
    out = common_module.plan_edit_entry()
    assert out.startswith("- @bob: `@qailify edit_plan tighten`")
    assert "Generated in 1m 30s" in out
    assert "$0.0400" in out


def test_plan_edit_entry_only_commenter(common_module, env):
    env.setenv("QAILIFY_COMMENTER", "carol")
    assert common_module.plan_edit_entry() == "- @carol"


def test_plan_edit_entry_only_trigger(common_module, env):
    env.setenv("QAILIFY_TRIGGER", "@qailify edit_plan x")
    assert common_module.plan_edit_entry() == "- `@qailify edit_plan x`"


def test_plan_edit_entry_empty(common_module):
    assert common_module.plan_edit_entry() == ""


# ---- plan_reviewed_block ------------------------------------------------


def test_plan_reviewed_block_empty_when_no_url(common_module):
    assert common_module.plan_reviewed_block("", "label") == ""


def test_plan_reviewed_block_minimal(common_module):
    out = common_module.plan_reviewed_block("https://x", "QA review on Linear")
    assert out.startswith("\n\n" + common_module.PLAN_REVIEWED_MARKER + "\n")
    assert "**Last reviewed:** [QA review on Linear](https://x)" in out
    # No commenter / trigger / runtime → no soft-break runtime line.
    assert "  \n_" not in out


def test_plan_reviewed_block_full(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 305))
    _set_cost_file(tmp_path, [{"cost_usd": 0.30}])
    out = common_module.plan_reviewed_block(
        "https://linear.app/x/issue/ABC-1#comment-2",
        "QA review on Linear",
        total_usd=0.42,
    )
    # Header line
    assert (
        "**Last reviewed:** [QA review on Linear](https://linear.app/x/issue/ABC-1#comment-2)"
        in out
    )
    assert "by @alice" in out
    assert "— `@qailify review`" in out
    assert "  \n_" not in out
    assert "Generated in 5m 5s" in out
    assert "API cost: $0.3000" in out
    assert "Total API cost" not in out


def test_plan_reviewed_block_omits_cumulative_total(common_module, env, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")
    _set_cost_file(tmp_path, [{"cost_usd": 0.30}])
    out = common_module.plan_reviewed_block("https://linear.app/x", "QA review on Linear", 0.90)
    assert "API cost: $0.3000" in out
    assert "Total API cost" not in out


# ---- strip_section ------------------------------------------------------


@pytest.fixture
def four_section_body(common_module):
    return (
        "[plan body]\n\n"
        "---\n"
        f"{common_module.PLAN_FOOTER_MARKER}\n_trigger_\n\n"
        f"{common_module.PLAN_EDITS_MARKER}\n**Edits:**\n- bullet\n\n"
        f"{common_module.PLAN_REVIEWED_MARKER}\n**Last reviewed:** ...\n\n"
        f"{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.5_"
    )


def test_strip_section_drops_only_target(common_module, four_section_body):
    out = common_module.strip_section(four_section_body, common_module.PLAN_REVIEWED_MARKER)
    assert common_module.PLAN_REVIEWED_MARKER not in out
    assert common_module.PLAN_FOOTER_MARKER in out
    assert common_module.PLAN_EDITS_MARKER in out
    assert common_module.PLAN_TOTALS_MARKER in out  # preserved


def test_strip_section_first_section(common_module, four_section_body):
    """Drop plan-footer specifically (not the whole footer region)."""
    out = common_module.strip_section(four_section_body, common_module.PLAN_FOOTER_MARKER)
    assert common_module.PLAN_FOOTER_MARKER not in out
    assert common_module.PLAN_EDITS_MARKER in out
    assert common_module.PLAN_TOTALS_MARKER in out


def test_strip_section_last_section(common_module, four_section_body):
    out = common_module.strip_section(four_section_body, common_module.PLAN_TOTALS_MARKER)
    assert common_module.PLAN_TOTALS_MARKER not in out
    assert common_module.PLAN_REVIEWED_MARKER in out


def test_strip_section_no_match(common_module):
    body = "no marker here"
    assert common_module.strip_section(body, common_module.PLAN_TOTALS_MARKER) == body


def test_strip_section_only_section_drops_separator(common_module):
    """When the section is the entire footer region, drop the dangling `---` too."""
    body = (
        f"[plan body]\n\n---\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.5_"
    )
    out = common_module.strip_section(body, common_module.PLAN_TOTALS_MARKER)
    assert "[plan body]" in out
    assert "---" not in out


# ---- strip_from_marker --------------------------------------------------


def test_strip_from_marker(common_module):
    body = f"[plan body]\n\n---\n{common_module.PLAN_FOOTER_MARKER}\n_stuff_\n"
    out = common_module.strip_from_marker(body, common_module.PLAN_FOOTER_MARKER)
    assert out == "[plan body]"


def test_strip_from_marker_no_match(common_module):
    assert common_module.strip_from_marker("hello", common_module.PLAN_FOOTER_MARKER) == "hello"


def test_strip_from_marker_no_separator(common_module):
    """Without a leading `---`, just truncate at the marker."""
    body = f"hello\n{common_module.PLAN_FOOTER_MARKER}\n_stuff_"
    out = common_module.strip_from_marker(body, common_module.PLAN_FOOTER_MARKER)
    assert out == "hello"


# ---- read_cumulative_cost / update_cumulative_cost ---------------------


def test_read_cumulative_cost_present(common_module):
    body = f"...\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.4231_"
    assert common_module.read_cumulative_cost(body) == 0.4231


def test_read_cumulative_cost_absent(common_module):
    assert common_module.read_cumulative_cost("nothing") == 0.0


def test_read_cumulative_cost_empty(common_module):
    assert common_module.read_cumulative_cost("") == 0.0


def test_current_cumulative_cost_reads_latest_plan(common_module, monkeypatch):
    body = f"[plan]\n\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.4200_"
    monkeypatch.setattr(
        common_module,
        "find_comment_by_marker",
        lambda pr, marker, startswith=False: (
            "123" if (pr, marker, startswith) == ("42", common_module.PLAN_MARKER, True) else ""
        ),
    )
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: body)
    assert common_module.current_cumulative_cost("42") == 0.42


def test_current_cumulative_cost_missing_plan(common_module, monkeypatch):
    monkeypatch.setattr(common_module, "find_comment_by_marker", lambda *a, **kw: "")
    assert common_module.current_cumulative_cost("42") == 0.0


def test_current_cumulative_cost_read_failure_falls_back(common_module, monkeypatch):
    monkeypatch.setattr(common_module, "find_comment_by_marker", lambda *a, **kw: "123")

    def boom(cid):
        raise RuntimeError("nope")

    monkeypatch.setattr(common_module, "get_comment_body", boom)
    assert common_module.current_cumulative_cost("42") == 0.0


def test_update_cumulative_cost_creates_section(common_module, monkeypatch):
    patches = []
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: "[plan body]")
    monkeypatch.setattr(common_module, "patch_comment", lambda cid, b: patches.append((cid, b)))
    total = common_module.update_cumulative_cost("123", 0.05)
    assert total == 0.05
    assert len(patches) == 1
    assert "qailify:plan-total-usd: 0.0500" in patches[0][1]
    assert "Total API cost" not in patches[0][1]
    assert common_module.PLAN_TOTALS_MARKER in patches[0][1]
    assert common_module.read_cumulative_cost(patches[0][1]) == 0.05


def test_update_cumulative_cost_bumps_existing(common_module, monkeypatch):
    body = f"[plan]\n\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.10_"
    patches = []
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(common_module, "patch_comment", lambda cid, b: patches.append((cid, b)))
    total = common_module.update_cumulative_cost("123", 0.05)
    assert total == pytest.approx(0.15)
    assert "$0.1500" in patches[0][1]
    assert "Total API cost on this PR: $0.1500" in patches[0][1]
    # Make sure we didn't duplicate the section.
    assert patches[0][1].count(common_module.PLAN_TOTALS_MARKER) == 1


def test_update_cumulative_cost_empty_id(common_module):
    assert common_module.update_cumulative_cost("", 0.05) == 0.0


def test_update_cumulative_cost_zero_increment_returns_current(common_module, monkeypatch):
    """Zero increment returns the current total and preserves visible totals
    from prior runs while adding hidden storage."""
    body = f"[plan]\n\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.4200_"
    patches = []
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(common_module, "patch_comment", lambda cid, b: patches.append((cid, b)))
    total = common_module.update_cumulative_cost("123", 0.0)
    assert total == 0.42
    assert "qailify:plan-total-usd: 0.4200" in patches[0][1]
    assert "Total API cost on this PR: $0.4200" in patches[0][1]


def test_update_cumulative_cost_normalizes_format(common_module, monkeypatch):
    """Non-canonical existing format ($0.42) gets rewritten to $0.4200 even
    when the increment is zero — keeps every plan-totals line consistent."""
    body = f"[plan]\n\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.42_"
    patches = []
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(common_module, "patch_comment", lambda cid, b: patches.append((cid, b)))
    common_module.update_cumulative_cost("123", 0.0)
    assert "$0.4200" in patches[0][1]


def test_update_cumulative_cost_negative_increment_clamped(common_module, monkeypatch):
    """Negative increments are clamped to 0 (no rollback)."""
    body = f"[plan]\n\n{common_module.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.10_"
    monkeypatch.setattr(common_module, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(common_module, "patch_comment", lambda cid, b: None)
    total = common_module.update_cumulative_cost("123", -1.0)
    assert total == 0.10


# ---- _gh_input_json -----------------------------------------------------


def test_gh_input_json_round_trip(common_module):
    path = common_module._gh_input_json('hello "world" \\ \n')
    try:
        with open(path) as f:
            data = json.load(f)
        assert data == {"body": 'hello "world" \\ \n'}
    finally:
        os.unlink(path)


# ---- subprocess-mocked: post / patch / get / find / sweep / delete ----


class _FakeRun:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode

    def check_returncode(self):
        if self.returncode != 0:
            raise subprocess.CalledProcessError(self.returncode, "cmd")


def test_post_comment_success(common_module, monkeypatch):
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return _FakeRun(stdout="789012\n")

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    cid = common_module.post_comment("42", "hello body")
    assert cid == "789012"
    assert seen[0][0] == "gh"
    assert "issues/42/comments" in " ".join(seen[0])


def test_post_comment_failure_raises(common_module, monkeypatch):
    def fake(cmd, **kw):
        return _FakeRun(stderr="auth", returncode=1)

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    with pytest.raises(subprocess.CalledProcessError):
        common_module.post_comment("42", "x")


def test_patch_comment_success(common_module, monkeypatch):
    monkeypatch.setattr(common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(stdout="ok"))
    common_module.patch_comment("999", "new body")  # no exception → ok


def test_patch_comment_failure(common_module, monkeypatch):
    monkeypatch.setattr(common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(returncode=1))
    with pytest.raises(subprocess.CalledProcessError):
        common_module.patch_comment("999", "x")


def test_get_comment_body(common_module, monkeypatch):
    monkeypatch.setattr(
        common_module.subprocess,
        "run",
        lambda cmd, **kw: _FakeRun(stdout=json.dumps({"body": "hi"})),
    )
    assert common_module.get_comment_body("123") == "hi"


def test_get_comment_body_missing_field(common_module, monkeypatch):
    monkeypatch.setattr(
        common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(stdout=json.dumps({}))
    )
    assert common_module.get_comment_body("123") == ""


def test_find_comment_by_marker_contains(common_module, monkeypatch):
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return _FakeRun(stdout="555\n")

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    cid = common_module.find_comment_by_marker("42", "<!-- qailify:plan:v1 -->")
    assert cid == "555"
    # contains() not startswith()
    jq = " ".join(seen[0])
    assert "contains" in jq
    assert "startswith" not in jq


def test_find_comment_by_marker_startswith(common_module, monkeypatch):
    seen = []

    def fake(cmd, **kw):
        seen.append(cmd)
        return _FakeRun(stdout="")

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    out = common_module.find_comment_by_marker("42", common_module.PLAN_MARKER, startswith=True)
    assert out == ""
    assert "startswith" in " ".join(seen[0])


def test_find_comment_by_marker_failure(common_module, monkeypatch, capsys):
    def fake(cmd, **kw):
        return _FakeRun(stderr="boom", returncode=1)

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    assert common_module.find_comment_by_marker("42", "marker") == ""
    err = capsys.readouterr().err
    assert "comment lookup failed" in err


def test_sweep_marker_comments_deletes_each(common_module, monkeypatch):
    deletes = []

    def fake(cmd, **kw):
        if "DELETE" in cmd:
            deletes.append(cmd)
            return _FakeRun(returncode=0)
        return _FakeRun(stdout="111\n222\n333\n")

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    n = common_module.sweep_marker_comments("42", "<!-- qailify:invalid:v1 -->")
    assert n == 3
    assert len(deletes) == 3


def test_sweep_marker_comments_query_failure(common_module, monkeypatch, capsys):
    monkeypatch.setattr(
        common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(stderr="nope", returncode=1)
    )
    assert common_module.sweep_marker_comments("42", "marker") == 0
    assert "sweep query failed" in capsys.readouterr().err


def test_sweep_marker_comments_skips_failed_delete(common_module, monkeypatch):
    """Delete failures don't increment the counter."""
    delete_outcomes = iter([0, 1, 0])  # second delete fails

    def fake(cmd, **kw):
        if "DELETE" in cmd:
            rc = next(delete_outcomes)
            return _FakeRun(returncode=rc, stderr="x" if rc else "")
        return _FakeRun(stdout="1\n2\n3\n")

    monkeypatch.setattr(common_module.subprocess, "run", fake)
    assert common_module.sweep_marker_comments("42", "marker") == 2


def test_delete_comment_safe_success(common_module, monkeypatch):
    monkeypatch.setattr(common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(returncode=0))
    assert common_module.delete_comment_safe("123") is True


def test_delete_comment_safe_failure(common_module, monkeypatch, capsys):
    monkeypatch.setattr(
        common_module.subprocess, "run", lambda cmd, **kw: _FakeRun(stderr="403", returncode=1)
    )
    assert common_module.delete_comment_safe("123") is False
    assert "delete comment 123 failed" in capsys.readouterr().err


def test_sweep_stale_response_comments_calls_each_marker(common_module, monkeypatch):
    swept = []
    monkeypatch.setattr(common_module, "sweep_marker_comments", lambda pr, m: swept.append(m) or 1)
    common_module.sweep_stale_response_comments("42")
    assert swept == list(common_module.STALE_RESPONSE_MARKERS)


# ---- write_github_env / write_github_output ----------------------------


def test_write_github_env(common_module, env, tmp_path):
    f = tmp_path / "gh_env"
    f.write_text("")
    env.setenv("GITHUB_ENV", str(f))
    common_module.write_github_env(FOO="bar", BAZ="qux")
    body = f.read_text()
    assert "FOO=bar" in body
    assert "BAZ=qux" in body


def test_write_github_output_simple(common_module, env, tmp_path):
    f = tmp_path / "gh_out"
    f.write_text("")
    env.setenv("GITHUB_OUTPUT", str(f))
    common_module.write_github_output(skip="false", command="plan")
    body = f.read_text()
    assert "skip=false" in body
    assert "command=plan" in body


def test_write_github_output_multiline_uses_heredoc(common_module, env, tmp_path):
    f = tmp_path / "gh_out"
    f.write_text("")
    env.setenv("GITHUB_OUTPUT", str(f))
    common_module.write_github_output(content="line1\nline2\nline3")
    body = f.read_text()
    assert "content<<QAILIFY_EOF" in body
    assert "line1\nline2\nline3" in body
    assert body.rstrip().endswith("QAILIFY_EOF")
