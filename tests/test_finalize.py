"""Tests for scripts/finalize.py."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time

import pytest


@pytest.fixture
def fz(env):
    """Fresh `finalize` module (depends on a fresh `common` too)."""
    if "common" in sys.modules:
        importlib.reload(sys.modules["common"])
    if "finalize" in sys.modules:
        return importlib.reload(sys.modules["finalize"])
    import finalize  # noqa: F401
    return sys.modules["finalize"]


# ---- error_body --------------------------------------------------------

def test_error_body_minimal(fz):
    out = fz.error_body("plan", "alice", "")
    assert "<!-- qailify:error:v1 -->" in out
    assert "## ❌ QAIlify — error in `plan`" in out
    assert "@alice" in out
    assert "missing `ANTHROPIC_API_KEY` secret" in out
    assert "app failed to start" not in out  # plan doesn't boot the app


def test_error_body_review_mentions_app(fz):
    out = fz.error_body("review", "alice", "")
    assert "app failed to start" in out


def test_error_body_truncates_long_claude_output(fz):
    long_text = "x" * 1500
    out = fz.error_body("plan", "alice", long_text)
    assert "**Last Claude message:**" in out
    assert "…" in out  # truncation marker
    assert out.count("x") < 1500


def test_error_body_short_claude_output_no_ellipsis(fz):
    out = fz.error_body("plan", "alice", "short")
    assert "short" in out
    assert "…" not in out


def test_error_body_includes_workflow_log_link(fz):
    out = fz.error_body("review", "alice", "")
    assert "actions/runs/12345" in out


def test_error_body_includes_failed_after(fz, env):
    env.setenv("QAILIFY_START_TIME", str(int(time.time()) - 90))
    out = fz.error_body("plan", "alice", "")
    assert "_Failed after 1m 30s_" in out


# ---- _find_plan_comment ------------------------------------------------

def test_find_plan_comment(fz, env, monkeypatch):
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(
        fz, "find_comment_by_marker",
        lambda pr, marker, **kw: "555" if pr == "42" and kw.get("startswith") else "",
    )
    assert fz._find_plan_comment() == "555"


# ---- _stamp_plan_initial_footer ----------------------------------------

def test_stamp_plan_initial_footer_skips_when_empty(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_footer_block", lambda: "")
    fz._stamp_plan_initial_footer("123")
    assert "skipping stamp" in capsys.readouterr().out


def test_stamp_plan_initial_footer_appends(fz, monkeypatch):
    monkeypatch.setattr(fz, "plan_footer_block", lambda: "\n\n---\nfooter")
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: "body")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_plan_initial_footer("123")
    assert patches == [("123", "body\n\n---\nfooter")]


def test_stamp_plan_initial_footer_swallows_errors(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_footer_block", lambda: "footer")
    monkeypatch.setattr(fz, "get_comment_body",
                        lambda cid: (_ for _ in ()).throw(RuntimeError("boom")))
    fz._stamp_plan_initial_footer("123")  # no raise
    assert "plan footer stamp failed" in capsys.readouterr().err


# ---- _stamp_simple_footer ----------------------------------------------

def test_stamp_simple_footer_skips_when_no_id(fz, monkeypatch):
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda c, b: patches.append(c))
    monkeypatch.setattr(fz, "footer_block", lambda **kw: "footer")
    fz._stamp_simple_footer("", "x")
    assert patches == []


def test_stamp_simple_footer_skips_when_no_footer(fz, monkeypatch):
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda c, b: patches.append(c))
    monkeypatch.setattr(fz, "footer_block", lambda **kw: "")
    fz._stamp_simple_footer("123", "x")
    assert patches == []


def test_stamp_simple_footer_appends(fz, monkeypatch):
    monkeypatch.setattr(fz, "footer_block", lambda **kw: "\n\n---\nfooter")
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: "body")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_simple_footer("123", "label")
    assert patches == [("123", "body\n\n---\nfooter")]


# ---- _post_error_and_exit ----------------------------------------------

def test_post_error_and_exit_patches_existing(fz, env, monkeypatch):
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(fz, "post_comment", lambda pr, b: pytest.fail("should patch"))
    with pytest.raises(SystemExit) as exc:
        fz._post_error_and_exit("plan")
    assert exc.value.code == 1
    assert patches[0][0] == "777"
    assert "QAIlify — error in `plan`" in patches[0][1]


def test_post_error_and_exit_posts_fresh_when_no_status(fz, env, monkeypatch):
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.delenv("QAILIFY_STATUS_COMMENT_ID", raising=False)
    posts = []
    monkeypatch.setattr(fz, "post_comment", lambda pr, b: posts.append((pr, b)) or "999")
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: pytest.fail("should post"))
    with pytest.raises(SystemExit):
        fz._post_error_and_exit("review")
    assert posts[0][0] == "42"
    assert "review" in posts[0][1]


# ---- _stamp_review_link_on_plan ----------------------------------------

def test_stamp_review_link_no_plan_id_skips(fz, monkeypatch, capsys):
    fz._stamp_review_link_on_plan("", "https://x", "https://pr#1")
    assert "no plan comment found" in capsys.readouterr().out


def test_stamp_review_link_no_link_skips(fz, monkeypatch, capsys):
    fz._stamp_review_link_on_plan("123", None, None)
    assert "no review link available" in capsys.readouterr().out


def test_stamp_review_link_prefers_linear(fz, monkeypatch):
    patches = []
    body = (
        "[plan]\n\n"
        f"{fz.PLAN_TOTALS_MARKER}\n_Cumulative API cost: $0.42_"
    )
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_review_link_on_plan("123", "https://linear.app/x", "https://pr#1",
                                   total_usd=0.42)
    assert "linear.app" in patches[0][1]
    assert "QA review on Linear" in patches[0][1]
    # Plan-totals (the literal body we set up) stays at the very end.
    assert patches[0][1].rstrip().endswith("$0.42_")
    # The new plan-reviewed block carries the formatted total.
    assert "$0.4200" in patches[0][1]


def test_stamp_review_link_falls_back_to_pr(fz, monkeypatch):
    patches = []
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: "[plan]")
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_review_link_on_plan("123", None, "https://github.com/x/y/pull/1#issuecomment-2")
    assert "QA review on this PR" in patches[0][1]
    assert "issuecomment-2" in patches[0][1]


def test_stamp_review_link_replaces_existing(fz, monkeypatch):
    """A second review run replaces the prior plan-reviewed block, not stack."""
    body = (
        "[plan]\n\n"
        f"{fz.PLAN_REVIEWED_MARKER}\n**Last reviewed:** [old](url)\n\n"
        f"{fz.PLAN_TOTALS_MARKER}\n_Cumulative API cost: $0.10_"
    )
    patches = []
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_review_link_on_plan("123", "https://new", None, total_usd=0.20)
    new_body = patches[0][1]
    assert "old" not in new_body
    assert "https://new" in new_body
    assert new_body.count(fz.PLAN_REVIEWED_MARKER) == 1
    assert "$0.2000" in new_body


# ---- _append_plan_edit_entry -------------------------------------------

def _setup_edit_entry_test(fz, monkeypatch, *, pre_edit=None, current_body="[plan body]"):
    """Stub out env, plan_edit_entry, _find_plan_comment, file IO, and gh calls.
    Returns the list that captures patch_comment(cid, body) calls."""
    monkeypatch.setattr(fz, "plan_edit_entry", lambda: "- @bob: `@qailify edit_plan x`")
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "987")
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: current_body)
    if pre_edit is None:
        monkeypatch.setattr(fz.os.path, "exists", lambda p: False)
    else:
        monkeypatch.setattr(fz.os.path, "exists", lambda p: True)
        # Use a closure to fake `open()` for the pre-edit path only.
        real_open = open

        def fake_open(path, *args, **kw):
            if str(path) == fz.PLAN_PRE_EDIT_PATH:
                from io import StringIO
                return StringIO(pre_edit)
            return real_open(path, *args, **kw)
        monkeypatch.setattr("builtins.open", fake_open)
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    return patches


def test_append_edit_entry_first_edit_creates_section(fz, monkeypatch):
    pre_edit = (
        "<!-- qailify:plan:v1 -->\n## QA Plan\nbody\n\n---\n"
        f"{fz.PLAN_FOOTER_MARKER}\n_Triggered by @alice · API cost: $0.05_"
    )
    patches = _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit,
                                     current_body="<!-- qailify:plan:v1 -->\n## QA Plan\nedited body")
    fz._append_plan_edit_entry()
    assert len(patches) == 1
    body = patches[0][1]
    assert fz.PLAN_FOOTER_MARKER in body
    assert fz.PLAN_EDITS_MARKER in body
    assert "**Edits:**" in body
    assert "@bob: `@qailify edit_plan x`" in body
    assert "Triggered by @alice" in body  # original preserved


def test_append_edit_entry_subsequent_edit_appends_bullet(fz, monkeypatch):
    pre_edit = (
        "<!-- qailify:plan:v1 -->\n## QA Plan\nbody\n\n---\n"
        f"{fz.PLAN_FOOTER_MARKER}\n_Triggered by @alice · API cost: $0.05_\n\n"
        f"{fz.PLAN_EDITS_MARKER}\n**Edits:**\n- @alice: `@qailify edit_plan first`"
    )
    patches = _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit,
                                     current_body="<!-- qailify:plan:v1 -->\nbody")
    fz._append_plan_edit_entry()
    body = patches[0][1]
    assert "@alice: `@qailify edit_plan first`" in body
    assert "@bob: `@qailify edit_plan x`" in body
    # Single edits section, not duplicated.
    assert body.count(fz.PLAN_EDITS_MARKER) == 1


def test_append_edit_entry_drops_stale_review_keeps_totals(fz, monkeypatch):
    pre_edit = (
        "<!-- qailify:plan:v1 -->\n## QA Plan\nbody\n\n---\n"
        f"{fz.PLAN_FOOTER_MARKER}\n_trigger_\n\n"
        f"{fz.PLAN_REVIEWED_MARKER}\n**Last reviewed:** [old](url)\n\n"
        f"{fz.PLAN_TOTALS_MARKER}\n_Cumulative API cost: $0.42_"
    )
    patches = _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit,
                                     current_body="<!-- qailify:plan:v1 -->\nedited")
    fz._append_plan_edit_entry()
    body = patches[0][1]
    assert fz.PLAN_REVIEWED_MARKER not in body  # dropped
    assert fz.PLAN_TOTALS_MARKER in body  # preserved
    assert "Cumulative API cost: $0.42" in body


def test_append_edit_entry_legacy_plan_no_pre_edit(fz, monkeypatch, capsys):
    """No /tmp file: fall back to a fresh empty footer."""
    patches = _setup_edit_entry_test(fz, monkeypatch, pre_edit=None,
                                     current_body="[plan body]")
    fz._append_plan_edit_entry()
    body = patches[0][1]
    assert "Original `@qailify plan` trigger info unavailable" in body
    assert "@bob" in body
    assert "no pre-edit capture" in capsys.readouterr().out


def test_append_edit_entry_pre_edit_without_marker(fz, monkeypatch, capsys):
    """Pre-edit body has no plan-footer marker (legacy plan) → fallback."""
    pre_edit = "<!-- qailify:plan:v1 -->\n## QA Plan\nbody (no footer)"
    patches = _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit)
    fz._append_plan_edit_entry()
    assert "trigger info unavailable" in patches[0][1]
    assert "legacy plan" in capsys.readouterr().out


def test_append_edit_entry_skipped_when_no_entry(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_edit_entry", lambda: "")
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "987")
    fz._append_plan_edit_entry()
    assert "skipping plan history update" in capsys.readouterr().out


def test_append_edit_entry_skipped_when_no_plan(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_edit_entry", lambda: "- bullet")
    monkeypatch.setattr(fz.os.path, "exists", lambda p: False)
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    fz._append_plan_edit_entry()
    assert "no plan comment to update" in capsys.readouterr().out


# ---- _linear_graphql ---------------------------------------------------

class _FakeRun:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode
        self.stderr = ""


def test_linear_graphql_success(fz, monkeypatch):
    monkeypatch.setattr(fz.subprocess, "run",
                        lambda cmd, **kw: _FakeRun(stdout=json.dumps({"data": {"x": 1}})))
    assert fz._linear_graphql({"query": "{}"}, "key") == {"x": 1}


def test_linear_graphql_timeout(fz, monkeypatch, capsys):
    def raise_timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 30)
    monkeypatch.setattr(fz.subprocess, "run", raise_timeout)
    assert fz._linear_graphql({"query": "{}"}, "key") == {}
    assert "timed out" in capsys.readouterr().err


def test_linear_graphql_subprocess_error(fz, monkeypatch, capsys):
    def boom(cmd, **kw):
        raise OSError("nope")
    monkeypatch.setattr(fz.subprocess, "run", boom)
    assert fz._linear_graphql({"query": "{}"}, "key") == {}
    assert "invocation failed" in capsys.readouterr().err


def test_linear_graphql_non_json(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz.subprocess, "run",
                        lambda cmd, **kw: _FakeRun(stdout="<html>500</html>"))
    assert fz._linear_graphql({"query": "{}"}, "key") == {}
    assert "non-JSON" in capsys.readouterr().err


def test_linear_graphql_returns_empty_data(fz, monkeypatch):
    monkeypatch.setattr(fz.subprocess, "run",
                        lambda cmd, **kw: _FakeRun(stdout=json.dumps({"errors": ["x"]})))
    assert fz._linear_graphql({"query": "{}"}, "key") == {}


# ---- _post_linear ------------------------------------------------------

def test_post_linear_create(fz, monkeypatch):
    """No prior comment → commentCreate."""
    calls = []

    def fake(query, key):
        calls.append(query)
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": []}}}
        return {"commentCreate": {"success": True,
                                  "comment": {"url": "https://linear.app/c/new"}}}
    monkeypatch.setattr(fz, "_linear_graphql", fake)
    url = fz._post_linear("body", "uuid-1", "key", "42")
    assert url == "https://linear.app/c/new"
    assert any("commentCreate" in q["query"] for q in calls)


def test_post_linear_update_existing(fz, monkeypatch):
    """Prior `qailify:review:v1` comment found → commentUpdate."""
    def fake(query, key):
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": [
                {"id": "abc", "body": "<!-- qailify:review:v1 -->\nold"}
            ]}}}
        return {"commentUpdate": {"success": True,
                                  "comment": {"url": "https://linear.app/c/abc"}}}
    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid-1", "key", "42") == "https://linear.app/c/abc"


def test_post_linear_update_via_legacy_match(fz, monkeypatch):
    """No marker but body looks like our review → still match."""
    def fake(query, key):
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": [
                {"id": "abc", "body": "🧪 QA Review of [PR #42](url)"}
            ]}}}
        return {"commentUpdate": {"success": True,
                                  "comment": {"url": "https://linear.app/c/abc"}}}
    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid-1", "key", "42") == "https://linear.app/c/abc"


def test_post_linear_returns_none_on_failure(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "_linear_graphql",
                        lambda q, k: {} if "issue(id" in q["query"] else {"commentCreate": {"success": False}})
    assert fz._post_linear("body", "uuid", "key", "42") is None
    assert "commentCreate failed" in capsys.readouterr().err


def test_post_linear_skips_non_qailify_comments(fz, monkeypatch):
    """Existing non-QAIlify comments are ignored — we never replace them."""
    def fake(query, key):
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": [
                {"id": "human", "body": "looks great!"}
            ]}}}
        return {"commentCreate": {"success": True,
                                  "comment": {"url": "https://new"}}}
    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid", "key", "42") == "https://new"


# ---- finalize_simple orchestration -------------------------------------

def test_finalize_simple_failure_exits(fz, env, monkeypatch):
    env.setenv("OUTCOME", "failure")
    env.setenv("COMMAND", "plan")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(fz, "patch_comment", lambda c, b: None)
    monkeypatch.setattr(fz, "post_comment", lambda p, b: "999")
    with pytest.raises(SystemExit) as exc:
        fz.finalize_simple()
    assert exc.value.code == 1


def test_finalize_simple_plan_success(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "plan")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "888")
    env.setenv("PR_NUMBER", "42")
    calls = []
    monkeypatch.setattr(fz, "_stamp_plan_initial_footer",
                        lambda sid: calls.append(("stamp", sid)))
    monkeypatch.setattr(fz, "update_cumulative_cost",
                        lambda pid, inc: calls.append(("cum", pid, inc)) or 0.05)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.05)
    fz.finalize_simple()
    assert ("stamp", "888") in calls
    assert ("cum", "888", 0.05) in calls


def test_finalize_simple_edit_plan_success(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "edit_plan")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("PR_NUMBER", "42")
    calls = []
    monkeypatch.setattr(fz, "_stamp_simple_footer",
                        lambda sid, lbl: calls.append(("status", sid, lbl)))
    monkeypatch.setattr(fz, "_append_plan_edit_entry",
                        lambda: calls.append(("edit",)))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "555")
    monkeypatch.setattr(fz, "update_cumulative_cost",
                        lambda pid, inc: calls.append(("cum", pid, inc)) or 0.10)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.04)
    fz.finalize_simple()
    assert ("status", "777", "status-pointer") in calls
    assert ("edit",) in calls
    assert ("cum", "555", 0.04) in calls


def test_finalize_simple_unknown_command(fz, env, monkeypatch, capsys):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "weird")
    fz.finalize_simple()
    assert "unexpected command" in capsys.readouterr().out


# ---- finalize_review orchestration -------------------------------------

def test_finalize_review_failure_exits(fz, env, monkeypatch):
    env.setenv("OUTCOME", "failure")
    env.setenv("COMMAND", "review")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(fz, "patch_comment", lambda c, b: None)
    monkeypatch.setattr(fz, "post_comment", lambda p, b: "999")
    with pytest.raises(SystemExit) as exc:
        fz.finalize_review()
    assert exc.value.code == 1


def test_finalize_review_success_no_linear_inlines_pr(fz, env, monkeypatch, tmp_path):
    """No LINEAR_API_KEY → full report inlined on PR; review-link uses PR URL."""
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")

    pr_report = tmp_path / "review-ref.md"
    pr_report.write_text("<!-- qailify:review:v1 -->\nQA Review Complete")

    # Stub the upload module subimport via monkeypatch so it auto-restores.
    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    fake_mod.upload_all = staticmethod(lambda *a, **kw: {})
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)

    # Redirect /tmp/qailify-review-ref.md to our tmp file.
    real_exists = fz.os.path.exists
    real_open = open
    monkeypatch.setattr(
        fz.os.path, "exists",
        lambda p: True if p == "/tmp/qailify-review-ref.md" else real_exists(p),
    )
    monkeypatch.setattr(
        fz.os.path, "getsize",
        lambda p: 0 if p.endswith("linear-report.md") else 100,
    )

    def fake_open(path, *args, **kw):
        if path == "/tmp/qailify-review-ref.md":
            return real_open(pr_report, *args, **kw)
        return real_open(path, *args, **kw)
    monkeypatch.setattr("builtins.open", fake_open)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    stamps = []
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan",
                        lambda pid, lin, pr, total_usd=0: stamps.append((pid, lin, pr, total_usd)))

    fz.finalize_review()

    # PR comment was patched (status_id=777, content from pr_report).
    assert any(p[0] == "777" for p in patches)
    # Plan was stamped with PR fallback URL (no Linear).
    assert stamps[0][1] is None
    assert "issuecomment-777" in stamps[0][2]
    assert stamps[0][3] == 0.50  # total propagated


def _stub_review_files(monkeypatch, tmp_path, *, linear_uuid="lin-1",
                       linear_body="<!-- qailify:review:v1 -->\nFull report",
                       pr_body="<!-- qailify:review:v1 -->\nQA Review Complete"):
    """Place fake /tmp/qailify-* files via monkeypatched os.path + open()."""
    files = {}
    if linear_body is not None:
        path = tmp_path / "linear.md"
        path.write_text(linear_body)
        files["/tmp/qailify-linear-report.md"] = str(path)
    if linear_uuid is not None:
        path = tmp_path / "uuid.txt"
        path.write_text(linear_uuid)
        files["/tmp/qailify-linear-issue-uuid.txt"] = str(path)
    if pr_body is not None:
        path = tmp_path / "pr.md"
        path.write_text(pr_body)
        files["/tmp/qailify-review-ref.md"] = str(path)
    return files


def _wire_review_io(monkeypatch, fz, files):
    real_exists = fz.os.path.exists
    real_getsize = fz.os.path.getsize
    real_open = open
    monkeypatch.setattr(fz.os.path, "exists",
                        lambda p: True if p in files else real_exists(p))
    monkeypatch.setattr(fz.os.path, "getsize",
                        lambda p: real_getsize(files[p]) if p in files else real_getsize(p))

    def fake_open(path, *a, **kw):
        return real_open(files.get(path, path), *a, **kw)
    monkeypatch.setattr("builtins.open", fake_open)


def test_finalize_review_linear_success(fz, env, monkeypatch, tmp_path):
    """LINEAR_API_KEY set + Linear report ready → posts to Linear, link
    propagated to PR comment + plan stamp."""
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("LINEAR_API_KEY", "key")

    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    fake_mod.upload_all = staticmethod(lambda *a, **kw: {})
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)

    files = _stub_review_files(
        monkeypatch, tmp_path,
        pr_body="<!-- qailify:review:v1 -->\nSee [QA review on Linear](https://linear.app/orig)",
    )
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    monkeypatch.setattr(fz, "_post_linear",
                        lambda *a, **kw: "https://linear.app/c/specific")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    stamps = []
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan",
                        lambda pid, lin, pr, total_usd=0: stamps.append((pid, lin, pr, total_usd)))

    fz.finalize_review()

    pr_patch = next(p for p in patches if p[0] == "777")
    # Linear comment URL substituted into the PR body.
    assert "https://linear.app/c/specific" in pr_patch[1]
    assert "https://linear.app/orig" not in pr_patch[1]
    # Plan stamped with the Linear URL (preferred over PR fallback).
    assert stamps[0][1] == "https://linear.app/c/specific"


def test_finalize_review_no_pr_report_stamps_footer(fz, env, monkeypatch, tmp_path):
    """Claude crashed before writing the PR report. We still stamp a footer
    onto the existing status comment so the user sees something."""
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("QAILIFY_COMMENTER", "alice")
    env.setenv("QAILIFY_TRIGGER", "@qailify review")

    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    fake_mod.upload_all = staticmethod(lambda *a, **kw: {})
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)

    # No fake files — both linear-report and pr-report do not exist.
    monkeypatch.setattr(fz.os.path, "exists",
                        lambda p: False if p.startswith("/tmp/qailify-") else True)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.30)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.20)
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: "old body")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan", lambda *a, **kw: None)

    fz.finalize_review()

    # Footer stamped onto existing status comment.
    assert patches[0][0] == "777"
    assert "old body" in patches[0][1]
    assert "Triggered by @alice" in patches[0][1]


def test_finalize_review_no_status_posts_fresh(fz, env, monkeypatch, tmp_path):
    """No QAILIFY_STATUS_COMMENT_ID → finalize posts a fresh PR comment."""
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.delenv("QAILIFY_STATUS_COMMENT_ID", raising=False)

    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    fake_mod.upload_all = staticmethod(lambda *a, **kw: {})
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)

    files = _stub_review_files(monkeypatch, tmp_path,
                               linear_body=None, linear_uuid=None)
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.20)
    posts = []
    monkeypatch.setattr(fz, "post_comment", lambda pr, b: posts.append((pr, b)) or "888")
    monkeypatch.setattr(fz, "patch_comment", lambda c, b: pytest.fail("should post fresh"))
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan", lambda *a, **kw: None)

    fz.finalize_review()
    assert posts[0][0] == "42"


# ---- main() dispatch ---------------------------------------------------

def test_main_review(fz, env, monkeypatch):
    called = []
    env.setenv("COMMAND", "review")
    monkeypatch.setattr(fz, "finalize_review", lambda: called.append("review"))
    monkeypatch.setattr(fz, "finalize_simple", lambda: called.append("simple"))
    fz.main()
    assert called == ["review"]


def test_main_plan(fz, env, monkeypatch):
    called = []
    env.setenv("COMMAND", "plan")
    monkeypatch.setattr(fz, "finalize_review", lambda: called.append("review"))
    monkeypatch.setattr(fz, "finalize_simple", lambda: called.append("simple"))
    fz.main()
    assert called == ["simple"]
