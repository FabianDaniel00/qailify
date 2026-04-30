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
    assert "**Likely cause:**" in out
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
    assert "Generated in" not in out


def test_error_body_extracts_likely_cause(fz):
    out = fz.error_body("review", "alice", "Error: ECONNREFUSED http://localhost:3000")
    assert "The app failed to start or was unreachable" in out


# ---- _find_plan_comment ------------------------------------------------


def test_find_plan_comment(fz, env, monkeypatch):
    env.setenv("PR_NUMBER", "42")
    monkeypatch.setattr(
        fz,
        "find_comment_by_marker",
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
    monkeypatch.setattr(
        fz, "get_comment_body", lambda cid: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    fz._stamp_plan_initial_footer("123")  # no raise
    assert "plan footer stamp failed" in capsys.readouterr().err


# ---- plan patching from Claude output files -----------------------------


def test_patch_plan_from_file_patches_status_and_deletes_duplicates(fz, env, monkeypatch, tmp_path):
    env.setenv("PR_NUMBER", "42")
    plan = tmp_path / "plan.md"
    plan.write_text(f"{fz.PLAN_MARKER}\n## 🧪 QAIlify — QA Review Plan")
    monkeypatch.setattr(fz, "PLAN_OUTPUT_PATH", str(plan))
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    deleted = []
    monkeypatch.setattr(
        fz, "_delete_duplicate_plan_comments", lambda pr, keep: deleted.append((pr, keep))
    )
    assert fz._patch_plan_from_file("123") is True
    assert patches == [("123", plan.read_text().strip())]
    assert deleted == [("42", "123")]


def test_patch_edit_plan_from_file_patches_plan_and_status(fz, env, monkeypatch, tmp_path):
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_COMMENTER", "alice")
    plan = tmp_path / "updated.md"
    plan.write_text(f"{fz.PLAN_MARKER}\n## 🧪 QAIlify — QA Review Plan\nupdated")
    monkeypatch.setattr(fz, "PLAN_UPDATED_OUTPUT_PATH", str(plan))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    assert fz._patch_edit_plan_from_file("777") is True
    assert patches[0] == ("999", plan.read_text().strip())
    assert patches[1][0] == "777"
    assert "plan updated" in patches[1][1]


def test_delete_duplicate_plan_comments(fz, monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if "DELETE" in cmd:
            return _FakeRun(returncode=0)
        return _FakeRun(stdout="111\n222\n")

    monkeypatch.setattr(fz.subprocess, "run", fake_run)
    fz._delete_duplicate_plan_comments("42", "222")
    assert any("issues/comments/111" in " ".join(cmd) for cmd in calls)
    assert not any("issues/comments/222" in " ".join(cmd) for cmd in calls)


def test_delete_duplicate_plan_comments_failure_and_empty_keep(fz, monkeypatch, capsys):
    calls = []

    def fail_run(cmd, **kw):
        calls.append(cmd)
        out = _FakeRun(returncode=1)
        out.stderr = "bad"
        return out

    monkeypatch.setattr(
        fz.subprocess,
        "run",
        fail_run,
    )
    fz._delete_duplicate_plan_comments("42", "")
    assert calls == []
    fz._delete_duplicate_plan_comments("42", "123")
    assert "duplicate plan lookup failed" in capsys.readouterr().err


def test_patch_plan_from_file_rejects_invalid_marker(fz, monkeypatch, tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_text("bad")
    monkeypatch.setattr(fz, "PLAN_OUTPUT_PATH", str(plan))
    with pytest.raises(RuntimeError):
        fz._patch_plan_from_file("123")


def test_patch_edit_plan_from_file_missing_and_invalid(fz, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(fz, "PLAN_UPDATED_OUTPUT_PATH", str(tmp_path / "missing.md"))
    assert fz._patch_edit_plan_from_file("777") is False

    plan = tmp_path / "updated.md"
    plan.write_text("bad")
    monkeypatch.setattr(fz, "PLAN_UPDATED_OUTPUT_PATH", str(plan))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    assert fz._patch_edit_plan_from_file("777") is False
    assert "no plan comment" in capsys.readouterr().out

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    with pytest.raises(RuntimeError):
        fz._patch_edit_plan_from_file("777")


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
        f"[plan]\n\n{fz.PLAN_TOTALS_MARKER}\n"
        "<!-- qailify:plan-total-usd: 0.4200 -->\n"
        "_Total API cost on this PR: $0.4200_"
    )
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_review_link_on_plan("123", "https://linear.app/x", "https://pr#1")
    assert "linear.app" in patches[0][1]
    assert "QA review on Linear" in patches[0][1]
    # Plan-totals (the literal body we set up) stays at the very end.
    assert patches[0][1].rstrip().endswith("$0.4200_")
    # The review block no longer duplicates the cumulative total.
    assert patches[0][1].count("Total API cost on this PR") == 1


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
        f"{fz.PLAN_TOTALS_MARKER}\n"
        "<!-- qailify:plan-total-usd: 0.1000 -->\n"
        "_Total API cost on this PR: $0.1000_"
    )
    patches = []
    monkeypatch.setattr(fz, "get_comment_body", lambda cid: body)
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    fz._stamp_review_link_on_plan("123", "https://new", None)
    new_body = patches[0][1]
    assert "old" not in new_body
    assert "https://new" in new_body
    assert new_body.count(fz.PLAN_REVIEWED_MARKER) == 1
    assert "Total API cost on this PR: $0.10" in new_body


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
    patches = _setup_edit_entry_test(
        fz,
        monkeypatch,
        pre_edit=pre_edit,
        current_body="<!-- qailify:plan:v1 -->\n## QA Plan\nedited body",
    )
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
    patches = _setup_edit_entry_test(
        fz, monkeypatch, pre_edit=pre_edit, current_body="<!-- qailify:plan:v1 -->\nbody"
    )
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
        f"{fz.PLAN_TOTALS_MARKER}\n_Total API cost on this PR: $0.42_"
    )
    patches = _setup_edit_entry_test(
        fz, monkeypatch, pre_edit=pre_edit, current_body="<!-- qailify:plan:v1 -->\nedited"
    )
    fz._append_plan_edit_entry()
    body = patches[0][1]
    assert fz.PLAN_REVIEWED_MARKER not in body  # dropped
    assert fz.PLAN_TOTALS_MARKER in body  # preserved
    assert "Total API cost on this PR: $0.42" in body


def test_append_edit_entry_missing_pre_edit_raises(fz, monkeypatch):
    _setup_edit_entry_test(fz, monkeypatch, pre_edit=None, current_body="[plan body]")
    with pytest.raises(RuntimeError, match="Missing pre-edit plan capture"):
        fz._append_plan_edit_entry()


def test_append_edit_entry_pre_edit_without_marker_raises(fz, monkeypatch):
    pre_edit = "<!-- qailify:plan:v1 -->\n## QA Plan\nbody (no footer)"
    _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit)
    with pytest.raises(RuntimeError, match="does not contain"):
        fz._append_plan_edit_entry()


def test_append_edit_entry_skipped_when_no_entry(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_edit_entry", lambda: "")
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "987")
    fz._append_plan_edit_entry()
    assert "skipping plan history update" in capsys.readouterr().out


def test_append_edit_entry_skipped_when_no_plan(fz, monkeypatch, capsys):
    monkeypatch.setattr(fz, "plan_edit_entry", lambda: "- bullet")
    pre_edit = (
        f"<!-- qailify:plan:v1 -->\n## QA Plan\nbody\n\n---\n{fz.PLAN_FOOTER_MARKER}\n_trigger_"
    )
    _setup_edit_entry_test(fz, monkeypatch, pre_edit=pre_edit)
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    fz._append_plan_edit_entry()
    assert "no plan comment to update" in capsys.readouterr().out


# ---- _linear_graphql ---------------------------------------------------


class _FakeRun:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode = stdout, returncode
        self.stderr = ""


def test_linear_graphql_success(fz, monkeypatch):
    monkeypatch.setattr(
        fz.subprocess, "run", lambda cmd, **kw: _FakeRun(stdout=json.dumps({"data": {"x": 1}}))
    )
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
    monkeypatch.setattr(fz.subprocess, "run", lambda cmd, **kw: _FakeRun(stdout="<html>500</html>"))
    assert fz._linear_graphql({"query": "{}"}, "key") == {}
    assert "non-JSON" in capsys.readouterr().err


def test_linear_graphql_returns_empty_data(fz, monkeypatch):
    monkeypatch.setattr(
        fz.subprocess, "run", lambda cmd, **kw: _FakeRun(stdout=json.dumps({"errors": ["x"]}))
    )
    assert fz._linear_graphql({"query": "{}"}, "key") == {}


# ---- _post_linear ------------------------------------------------------


def test_post_linear_create(fz, monkeypatch):
    """No prior comment → commentCreate."""
    calls = []

    def fake(query, key):
        calls.append(query)
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": []}}}
        return {"commentCreate": {"success": True, "comment": {"url": "https://linear.app/c/new"}}}

    monkeypatch.setattr(fz, "_linear_graphql", fake)
    url = fz._post_linear("body", "uuid-1", "key", "42")
    assert url == "https://linear.app/c/new"
    assert any("commentCreate" in q["query"] for q in calls)


def test_post_linear_update_existing_visible_signature(fz, monkeypatch):
    """Prior visible Linear QAIlify review comment found → commentUpdate."""

    def fake(query, key):
        if "issue(id" in query["query"]:
            return {
                "issue": {
                    "comments": {
                        "nodes": [
                            {
                                "id": "abc",
                                "body": "## 🧪 QA Review — [PR #42](https://github.com/o/r/pull/42)",
                            }
                        ]
                    }
                }
            }
        return {"commentUpdate": {"success": True, "comment": {"url": "https://linear.app/c/abc"}}}

    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid-1", "key", "42") == "https://linear.app/c/abc"


def test_post_linear_marker_only_comment_is_ignored(fz, monkeypatch):
    """Hidden markers are stripped before Linear posts, so marker-only bodies are ignored."""

    def fake(query, key):
        if "issue(id" in query["query"]:
            return {
                "issue": {
                    "comments": {
                        "nodes": [{"id": "old", "body": "<!-- qailify:review:v1 -->\nold"}]
                    }
                }
            }
        return {"commentCreate": {"success": True, "comment": {"url": "https://linear.app/c/new"}}}

    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid-1", "key", "42") == "https://linear.app/c/new"


def test_post_linear_returns_none_on_failure(fz, monkeypatch, capsys):
    monkeypatch.setattr(
        fz,
        "_linear_graphql",
        lambda q, k: {} if "issue(id" in q["query"] else {"commentCreate": {"success": False}},
    )
    assert fz._post_linear("body", "uuid", "key", "42") is None
    assert "commentCreate failed" in capsys.readouterr().err


def test_post_linear_skips_non_qailify_comments(fz, monkeypatch):
    """Existing non-QAIlify comments are ignored — we never replace them."""

    def fake(query, key):
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": [{"id": "human", "body": "looks great!"}]}}}
        return {"commentCreate": {"success": True, "comment": {"url": "https://new"}}}

    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("body", "uuid", "key", "42") == "https://new"


def test_post_linear_redacts_password(fz, env, monkeypatch):
    env.setenv("QAILIFY_APP_LOGIN_PROMPT", "Use password qailify-demo.")
    calls = []

    def fake(query, key):
        calls.append(query["query"])
        if "issue(id" in query["query"]:
            return {"issue": {"comments": {"nodes": []}}}
        return {"commentCreate": {"success": True, "comment": {"url": "https://new"}}}

    monkeypatch.setattr(fz, "_linear_graphql", fake)
    assert fz._post_linear("Report says password qailify-demo.", "uuid", "key", "42")
    assert "qailify-demo" not in calls[-1]
    assert "[redacted]" in calls[-1]


def test_upload_urls_requires_nested_destination_maps(fz):
    upload_result = {
        "linear": {"step-1.png": "https://linear/step-1.png"},
        "github": {"step-1.png": "../blob/step-1.png"},
    }
    assert fz._upload_urls(upload_result, "linear") == {"step-1.png": "https://linear/step-1.png"}
    assert fz._upload_urls({"step-1.png": "https://legacy-flat"}, "linear") == {}
    assert fz._upload_urls({"linear": []}, "linear") == {}


# ---- review JSON rendering ---------------------------------------------


def test_render_review_files_from_json_linear(fz, env, monkeypatch, tmp_path):
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_COMMENTER", "alice")
    results = tmp_path / "results.json"
    results.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "step": "1.1",
                        "status": "pass",
                        "note": "Added the todo.",
                        "screenshot": "step-1.png",
                        "console": [],
                    }
                ],
                "acceptance": [
                    {
                        "criterion": "All steps above pass.",
                        "status": "met",
                        "evidence": "Step 1.1 passed",
                    }
                ],
                "summary": {"passed": 1, "failed": 0, "warnings": 0},
            }
        )
    )
    linear_report = tmp_path / "linear.md"
    pr_report = tmp_path / "pr.md"
    uuid_file = tmp_path / "uuid.txt"
    monkeypatch.setattr(fz, "REVIEW_RESULTS_PATH", str(results))
    monkeypatch.setattr(fz, "LINEAR_REPORT_PATH", str(linear_report))
    monkeypatch.setattr(fz, "PR_REVIEW_REF_PATH", str(pr_report))
    monkeypatch.setattr(fz, "LINEAR_UUID_PATH", str(uuid_file))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "555")
    monkeypatch.setattr(
        fz,
        "get_comment_body",
        lambda cid: (
            f"{fz.PLAN_MARKER}\n"
            "## 🧪 QAIlify — QA Review Plan\n\n"
            "### 1. Todos\n"
            "- **Step 1.1** — Add todo -> **Expected:** appears\n\n"
            "### Acceptance\n"
            "- All steps above pass.\n\n"
            "---\n"
            "@alice — plan ready."
        ),
    )
    monkeypatch.setattr(
        fz,
        "read_context_json",
        lambda: {
            "pr": {
                "url": "https://github.com/o/r/pull/42",
                "headRefName": "feature",
            },
            "linear": {
                "tickets": [
                    {
                        "id": "lin-1",
                        "url": "https://linear.app/acme/issue/ABC-123/title",
                    }
                ]
            },
        },
    )
    assert fz._render_review_files_from_json("42") is True
    assert uuid_file.read_text() == "lin-1"
    assert "### 📋 Results" in linear_report.read_text()
    assert "![step-1]" not in linear_report.read_text()  # embedding happens later
    assert "QA review on Linear" in pr_report.read_text()


def test_render_review_files_from_json_prefers_ticket_with_uuid(fz, env, monkeypatch, tmp_path):
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_COMMENTER", "alice")
    results = tmp_path / "results.json"
    results.write_text(
        json.dumps(
            {
                "results": [{"step": "1.1", "status": "pass"}],
                "acceptance": [
                    {
                        "criterion": "All steps above pass.",
                        "status": "met",
                        "evidence": "Step 1.1 passed",
                    }
                ],
                "summary": {"passed": 1, "failed": 0, "warnings": 0},
            }
        )
    )
    linear_report = tmp_path / "linear.md"
    pr_report = tmp_path / "pr.md"
    uuid_file = tmp_path / "uuid.txt"
    monkeypatch.setattr(fz, "REVIEW_RESULTS_PATH", str(results))
    monkeypatch.setattr(fz, "LINEAR_REPORT_PATH", str(linear_report))
    monkeypatch.setattr(fz, "PR_REVIEW_REF_PATH", str(pr_report))
    monkeypatch.setattr(fz, "LINEAR_UUID_PATH", str(uuid_file))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    monkeypatch.setattr(
        fz,
        "read_context_json",
        lambda: {
            "pr": {},
            "linear": {
                "tickets": [
                    {"identifier": "ABC-123", "url": "https://linear.app/acme/issue/ABC-123"},
                    {
                        "id": "lin-1",
                        "identifier": "ABC-456",
                        "url": "https://linear.app/acme/issue/ABC-456",
                    },
                ]
            },
        },
    )
    assert fz._render_review_files_from_json("42") is True
    assert uuid_file.read_text() == "lin-1"
    assert "QA review on Linear" in pr_report.read_text()


def test_review_render_helpers_use_current_json_shape(fz):
    plan, acceptance = fz._split_plan_and_acceptance(f"{fz.PLAN_MARKER}\n## Plan")
    assert "## Plan" in plan
    assert "No unexpected console errors." in acceptance
    assert fz._status_label("fail") == "❌ Fail"
    assert fz._status_label("warn") == "⚠️ Warning"
    assert fz._acceptance_label("not_met") == "❌ Not met"
    assert fz._summary_counts({"summary": {"passed": 1, "failed": 1, "warnings": 1}}) == (
        1,
        1,
        1,
    )
    result_lines = fz._result_lines(
        [
            {"step": "1.1", "status": "warn", "note": "Needs attention", "console": ["err"]},
            {"step": "2.1", "status": "pass", "note": "Looks good"},
        ]
    )
    assert "**Step 1.1**" in result_lines[0]
    assert "**Console:** err" in result_lines[1]
    acceptance_lines = fz._acceptance_lines(
        {
            "acceptance": [
                {
                    "criterion": "All steps above pass.",
                    "status": "met",
                    "evidence": "Every step passed",
                }
            ]
        }
    )
    assert "Every step passed" in acceptance_lines[0]


def test_review_render_helpers_reject_legacy_missing_summary(fz):
    with pytest.raises(RuntimeError, match="missing summary object"):
        fz._summary_counts({"results": [{"status": "pass"}]})
    with pytest.raises(RuntimeError, match="missing acceptance list"):
        fz._acceptance_lines({})


def test_render_review_files_from_json_no_linear(fz, env, monkeypatch, tmp_path):
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_COMMENTER", "alice")
    results = tmp_path / "results.json"
    results.write_text(
        json.dumps(
            {
                "results": [{"step": "1.1", "status": "fail", "note": "Broken"}],
                "acceptance": [
                    {
                        "criterion": "All steps above pass.",
                        "status": "not_met",
                        "evidence": "Step 1.1 failed",
                    }
                ],
                "summary": {"passed": 0, "failed": 1, "warnings": 0},
            }
        )
    )
    linear_report = tmp_path / "linear.md"
    pr_report = tmp_path / "pr.md"
    uuid_file = tmp_path / "uuid.txt"
    monkeypatch.setattr(fz, "REVIEW_RESULTS_PATH", str(results))
    monkeypatch.setattr(fz, "LINEAR_REPORT_PATH", str(linear_report))
    monkeypatch.setattr(fz, "PR_REVIEW_REF_PATH", str(pr_report))
    monkeypatch.setattr(fz, "LINEAR_UUID_PATH", str(uuid_file))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "")
    monkeypatch.setattr(fz, "read_context_json", lambda: {"pr": {}, "linear": {"tickets": []}})
    assert fz._render_review_files_from_json("42") is True
    assert uuid_file.read_text() == ""
    assert linear_report.read_text() == ""
    assert "❌ Fail" in pr_report.read_text()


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
    monkeypatch.setattr(fz, "_stamp_plan_initial_footer", lambda sid: calls.append(("stamp", sid)))
    monkeypatch.setattr(fz, "_patch_plan_from_file", lambda sid: True)
    monkeypatch.setattr(
        fz, "update_cumulative_cost", lambda pid, inc: calls.append(("cum", pid, inc)) or 0.05
    )
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.05)
    fz.finalize_simple()
    assert ("stamp", "888") in calls
    assert ("cum", "888", 0.05) in calls


def test_finalize_simple_plan_missing_output_posts_error(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "plan")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "888")
    monkeypatch.setattr(fz, "_patch_plan_from_file", lambda sid: False)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.05)
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(fz, "post_comment", lambda pr, b: pytest.fail("should patch status"))
    with pytest.raises(SystemExit) as exc:
        fz.finalize_simple()
    assert exc.value.code == 1
    assert patches[0][0] == "888"
    assert "did not write /tmp/qailify-plan.md" in patches[0][1]


def test_finalize_simple_edit_plan_success(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "edit_plan")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("PR_NUMBER", "42")
    calls = []
    monkeypatch.setattr(fz, "_patch_edit_plan_from_file", lambda sid: True)
    monkeypatch.setattr(
        fz, "_stamp_simple_footer", lambda sid, lbl: calls.append(("status", sid, lbl))
    )
    monkeypatch.setattr(fz, "_append_plan_edit_entry", lambda: calls.append(("edit",)))
    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "555")
    monkeypatch.setattr(
        fz, "update_cumulative_cost", lambda pid, inc: calls.append(("cum", pid, inc)) or 0.10
    )
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.04)
    fz.finalize_simple()
    assert ("status", "777", "status-pointer") in calls
    assert ("edit",) in calls
    assert ("cum", "555", 0.04) in calls


def test_finalize_simple_edit_plan_missing_output_posts_error(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "edit_plan")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    monkeypatch.setattr(fz, "_patch_edit_plan_from_file", lambda sid: False)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.04)
    monkeypatch.setattr(
        fz, "_stamp_simple_footer", lambda *a, **kw: pytest.fail("should not stamp")
    )
    monkeypatch.setattr(fz, "_append_plan_edit_entry", lambda: pytest.fail("should not append"))
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    with pytest.raises(SystemExit) as exc:
        fz.finalize_simple()
    assert exc.value.code == 1
    assert patches[0][0] == "777"
    assert "did not write /tmp/qailify-plan-updated.md" in patches[0][1]


def test_finalize_simple_edit_plan_missing_pre_edit_posts_error(fz, env, monkeypatch):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "edit_plan")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    monkeypatch.setattr(fz, "_patch_edit_plan_from_file", lambda sid: True)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.04)
    monkeypatch.setattr(fz, "_stamp_simple_footer", lambda *a, **kw: None)
    monkeypatch.setattr(
        fz,
        "_append_plan_edit_entry",
        lambda: (_ for _ in ()).throw(RuntimeError("missing pre-edit")),
    )
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    with pytest.raises(SystemExit) as exc:
        fz.finalize_simple()
    assert exc.value.code == 1
    assert patches[0][0] == "777"
    assert "missing pre-edit" in patches[0][1]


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
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    # Redirect /tmp/qailify-review-ref.md to our tmp file.
    real_exists = fz.os.path.exists
    real_open = open
    monkeypatch.setattr(
        fz.os.path,
        "exists",
        lambda p: True if p == "/tmp/qailify-review-ref.md" else real_exists(p),
    )
    monkeypatch.setattr(
        fz.os.path,
        "getsize",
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
    monkeypatch.setattr(
        fz,
        "_stamp_review_link_on_plan",
        lambda pid, lin, pr: stamps.append((pid, lin, pr)),
    )

    fz.finalize_review()

    # PR comment was patched (status_id=777, content from pr_report).
    pr_patch = next(p for p in patches if p[0] == "777")
    assert "Total API cost on this PR: $0.5000" in pr_patch[1]
    # Plan was stamped with PR fallback URL (no Linear).
    assert stamps[0][1] is None
    assert "issuecomment-777" in stamps[0][2]


def _stub_review_files(
    monkeypatch,
    tmp_path,
    *,
    linear_uuid="lin-1",
    linear_body="<!-- qailify:review:v1 -->\nFull report",
    pr_body="<!-- qailify:review:v1 -->\nQA Review Complete",
):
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
    monkeypatch.setattr(fz.os.path, "exists", lambda p: True if p in files else real_exists(p))
    monkeypatch.setattr(
        fz.os.path, "getsize", lambda p: real_getsize(files[p]) if p in files else real_getsize(p)
    )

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
    env.setenv("GH_TOKEN", "tk")

    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    upload_calls = []

    def fake_upload(repo, pr, rid, linear_key, git_key):
        upload_calls.append((linear_key, git_key))
        return {}

    fake_mod.upload_all = staticmethod(fake_upload)
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    files = _stub_review_files(
        monkeypatch,
        tmp_path,
        pr_body="<!-- qailify:review:v1 -->\nSee [QA review on Linear](https://linear.app/orig)",
    )
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    monkeypatch.setattr(fz, "_post_linear", lambda *a, **kw: "https://linear.app/c/specific")
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    stamps = []
    monkeypatch.setattr(
        fz,
        "_stamp_review_link_on_plan",
        lambda pid, lin, pr: stamps.append((pid, lin, pr)),
    )

    fz.finalize_review()

    pr_patch = next(p for p in patches if p[0] == "777")
    # Linear comment URL substituted into the PR body.
    assert "https://linear.app/c/specific" in pr_patch[1]
    assert "https://linear.app/orig" not in pr_patch[1]
    # Plan stamped with the Linear URL (preferred over PR fallback).
    assert stamps[0][1] == "https://linear.app/c/specific"
    # Linear was the destination, so screenshots were not pushed to GitHub.
    assert upload_calls == [("key", "")]


def _fake_embed(text, urls):
    for filename, url in urls.items():
        text = text.replace(f"📸 {filename}", f"![{filename.removesuffix('.png')}]({url})")
    return text


def test_finalize_review_linear_uses_only_linear_screenshot_urls(fz, env, monkeypatch, tmp_path):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("LINEAR_API_KEY", "key")
    env.setenv("GH_TOKEN", "tk")

    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    (shot_dir / "step-1.png").write_bytes(b"png")
    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(shot_dir)
    fake_mod.embed = staticmethod(_fake_embed)
    upload_calls = []

    def fake_upload(repo, pr, rid, linear_key, git_key):
        upload_calls.append((linear_key, git_key))
        assert git_key == ""
        return {"linear": {"step-1.png": "https://linear-cdn/step-1.png"}, "github": {}}

    fake_mod.upload_all = staticmethod(fake_upload)
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    files = _stub_review_files(
        monkeypatch,
        tmp_path,
        linear_body="<!-- qailify:review:v1 -->\nFull report 📸 step-1.png",
        pr_body="<!-- qailify:review:v1 -->\nSee [QA review on Linear](https://linear.app/orig)",
    )
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    posted = []
    monkeypatch.setattr(
        fz, "_post_linear", lambda body, *a, **kw: posted.append(body) or "https://linear.app/c/1"
    )
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: None)
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan", lambda *a, **kw: None)

    fz.finalize_review()

    assert "https://linear-cdn/step-1.png" in posted[0]
    assert "../blob/qailify-screenshots" not in posted[0]
    assert upload_calls == [("key", "")]


def test_finalize_review_linear_post_failure_full_pr_fallback_uses_github_urls(
    fz, env, monkeypatch, tmp_path
):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("LINEAR_API_KEY", "key")
    env.setenv("GH_TOKEN", "tk")

    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    (shot_dir / "step-1.png").write_bytes(b"png")
    github_url = "../blob/qailify-screenshots/pr-42/run-12345/step-1.png?raw=true"
    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(shot_dir)
    fake_mod.embed = staticmethod(_fake_embed)
    upload_calls = []

    def fake_upload(repo, pr, rid, linear_key, git_key):
        upload_calls.append((linear_key, git_key))
        if git_key:
            return {"linear": {}, "github": {"step-1.png": github_url}}
        return {"linear": {}, "github": {}}

    fake_mod.upload_all = staticmethod(fake_upload)
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    files = _stub_review_files(
        monkeypatch,
        tmp_path,
        linear_body="<!-- qailify:review:v1 -->\nFull report 📸 step-1.png",
        pr_body="<!-- qailify:review:v1 -->\nSee [QA review on Linear](https://linear.app/orig)",
    )
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    monkeypatch.setattr(fz, "_post_linear", lambda *a, **kw: None)
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    stamps = []
    monkeypatch.setattr(
        fz,
        "_stamp_review_link_on_plan",
        lambda pid, lin, pr: stamps.append((pid, lin, pr)),
    )

    fz.finalize_review()

    pr_patch = next(p for p in patches if p[0] == "777")
    assert "Full report" in pr_patch[1]
    assert "QA review on Linear" not in pr_patch[1]
    assert github_url in pr_patch[1]
    assert "raw.githubusercontent.com" not in pr_patch[1]
    assert stamps[0][1] is None
    assert "issuecomment-777" in stamps[0][2]
    assert upload_calls == [("key", ""), ("", "tk")]


def test_finalize_review_linear_key_missing_uuid_uses_full_pr_fallback(
    fz, env, monkeypatch, tmp_path
):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")
    env.setenv("LINEAR_API_KEY", "key")

    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    (shot_dir / "step-1.png").write_bytes(b"png")
    github_url = "../blob/qailify-screenshots/pr-42/run-12345/step-1.png?raw=true"
    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(shot_dir)
    fake_mod.embed = staticmethod(_fake_embed)
    fake_mod.upload_all = staticmethod(
        lambda *a, **kw: {"linear": {}, "github": {"step-1.png": github_url}}
    )
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    files = _stub_review_files(
        monkeypatch,
        tmp_path,
        linear_uuid="",
        linear_body="",
        pr_body="<!-- qailify:review:v1 -->\nPR fallback full report 📸 step-1.png",
    )
    _wire_review_io(monkeypatch, fz, files)

    monkeypatch.setattr(fz, "_find_plan_comment", lambda: "999")
    monkeypatch.setattr(fz, "update_cumulative_cost", lambda pid, inc: 0.50)
    monkeypatch.setattr(fz, "cost_usd", lambda: 0.30)
    monkeypatch.setattr(fz, "_post_linear", lambda *a, **kw: pytest.fail("no UUID"))
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(fz, "_stamp_review_link_on_plan", lambda *a, **kw: None)

    fz.finalize_review()

    pr_patch = next(p for p in patches if p[0] == "777")
    assert "PR fallback full report" in pr_patch[1]
    assert github_url in pr_patch[1]


def test_finalize_review_missing_json_posts_contract_error(fz, env, monkeypatch, tmp_path):
    env.setenv("OUTCOME", "success")
    env.setenv("COMMAND", "review")
    env.setenv("COMMENTER", "alice")
    env.setenv("PR_NUMBER", "42")
    env.setenv("QAILIFY_STATUS_COMMENT_ID", "777")

    fake_mod = type("M", (), {})
    fake_mod.SCREENSHOT_DIR = str(tmp_path / "shots")
    fake_mod.embed = staticmethod(lambda text, urls: text)
    fake_mod.upload_all = staticmethod(lambda *a, **kw: pytest.fail("should not upload"))
    monkeypatch.setitem(sys.modules, "upload_screenshots", fake_mod)

    real_exists = fz.os.path.exists
    monkeypatch.setattr(
        fz.os.path,
        "exists",
        lambda p: False if p == fz.REVIEW_RESULTS_PATH else real_exists(p),
    )
    patches = []
    monkeypatch.setattr(fz, "patch_comment", lambda cid, b: patches.append((cid, b)))
    monkeypatch.setattr(fz, "post_comment", lambda pr, b: pytest.fail("should patch status"))

    with pytest.raises(SystemExit) as exc:
        fz.finalize_review()
    assert exc.value.code == 1
    assert patches[0][0] == "777"
    assert "did not write /tmp/qailify-review-results.json" in patches[0][1]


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
    monkeypatch.setattr(fz, "_render_review_files_from_json", lambda pr: True)

    files = _stub_review_files(monkeypatch, tmp_path, linear_body=None, linear_uuid=None)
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
