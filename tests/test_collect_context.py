"""Tests for scripts/collect_context.py."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys

import pytest


@pytest.fixture
def cc(env, tmp_path, monkeypatch):
    if "collect_context" in sys.modules:
        mod = importlib.reload(sys.modules["collect_context"])
    else:
        import collect_context as mod
    monkeypatch.setattr(mod, "LINEAR_UUID_PATH", str(tmp_path / "linear-uuid.txt"))
    monkeypatch.setattr(mod, "PLAN_CURRENT_PATH", str(tmp_path / "plan-current.md"))
    return mod


def test_extract_linear_refs(cc):
    refs = cc._extract_linear_refs("See https://linear.app/acme/issue/ABC-123/title")
    assert refs == [
        {
            "workspace": "acme",
            "identifier": "ABC-123",
            "url": "https://linear.app/acme/issue/ABC-123",
        }
    ]


def test_trim_author_and_label_helpers(cc):
    assert "[truncated to 5 characters]" in cc._trim("abcdef", 5)
    assert cc._github_author({"author": {"login": "alice"}}) == "alice"
    assert cc._github_author({"author": "nobody"}) == ""
    assert cc._label_names(["bug", {"name": "feature"}]) == "bug, feature"
    assert cc._label_names([]) == "none"


def test_run_catches_exceptions(cc, monkeypatch):
    def boom(*a, **kw):
        raise OSError("no shell")

    monkeypatch.setattr(cc.subprocess, "run", boom)
    out = cc._run(["gh"])
    assert out.returncode == 1
    assert "no shell" in out.stderr


def test_gh_json_success_failure_and_non_json(cc, monkeypatch, capsys):
    monkeypatch.setattr(
        cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 0, '{"ok": true}', "")
    )
    assert cc._gh_json(["x"], {}) == {"ok": True}

    monkeypatch.setattr(cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 1, "", "nope"))
    assert cc._gh_json(["x"], {"fallback": True}) == {"fallback": True}
    assert "failed" in capsys.readouterr().err

    monkeypatch.setattr(
        cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 0, "not-json", "")
    )
    assert cc._gh_json(["x"], []) == []
    assert "non-JSON" in capsys.readouterr().err


def test_gh_text_success_and_failure(cc, monkeypatch, capsys):
    monkeypatch.setattr(
        cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 0, "hello", "")
    )
    assert cc._gh_text(["x"]) == "hello"

    monkeypatch.setattr(cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 1, "", "bad"))
    assert cc._gh_text(["x"], "fallback") == "fallback"
    assert "failed" in capsys.readouterr().err


def test_flatten_pages(cc):
    assert cc._flatten_pages([[{"id": 1}], [{"id": 2}]]) == [{"id": 1}, {"id": 2}]
    assert cc._flatten_pages([{"id": 1}]) == [{"id": 1}]
    assert cc._flatten_pages({"id": 1}) == []


def test_linear_graphql_variants(cc, monkeypatch, capsys):
    monkeypatch.setattr(
        cc,
        "_run",
        lambda *a, **kw: subprocess.CompletedProcess([], 0, json.dumps({"data": {"x": 1}}), ""),
    )
    assert cc._linear_graphql({"query": "{}"}, "key") == {"x": 1}

    monkeypatch.setattr(cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 1, "", "down"))
    assert cc._linear_graphql({"query": "{}"}, "key") == {}
    assert "failed" in capsys.readouterr().err

    monkeypatch.setattr(
        cc, "_run", lambda *a, **kw: subprocess.CompletedProcess([], 0, "<html>", "")
    )
    assert cc._linear_graphql({"query": "{}"}, "key") == {}
    assert "non-JSON" in capsys.readouterr().err

    monkeypatch.setattr(
        cc,
        "_run",
        lambda *a, **kw: subprocess.CompletedProcess(
            [], 0, json.dumps({"errors": ["x"], "data": {"ok": True}}), ""
        ),
    )
    assert cc._linear_graphql({"query": "{}"}, "key") == {"ok": True}
    assert "errors" in capsys.readouterr().err


def test_collect_pr_filters_qailify_and_writes_plan(cc, env, monkeypatch, tmp_path):
    def fake_gh_json(args, default):
        joined = " ".join(args)
        if "pr view" in joined:
            return {
                "title": "PR",
                "body": "Body",
                "author": {"login": "alice"},
                "headRefName": "feat",
                "baseRefName": "main",
                "url": "https://github.com/o/r/pull/42",
                "labels": [],
                "files": [{"path": "app.py"}],
                "reviews": [{"author": {"login": "reviewer"}, "body": "Looks ok"}],
            }
        if "issues/42/comments" in joined:
            return [
                {"user": {"login": "bob"}, "body": "Human note", "created_at": "now"},
                {"user": {"login": "bot"}, "body": f"{cc.PLAN_MARKER}\nplan"},
                {"user": {"login": "bot"}, "body": "<!-- qailify:error:v1 -->\nold"},
            ]
        if "pulls/42/comments" in joined:
            return [{"user": {"login": "carol"}, "path": "app.py", "line": 3, "body": "Inline"}]
        return default

    monkeypatch.setattr(cc, "_gh_json", fake_gh_json)
    monkeypatch.setattr(cc, "_gh_text", lambda args: "+diff")
    out = cc._collect_pr("42")
    assert out["title"] == "PR"
    assert out["issue_comments"] == [{"author": "bob", "createdAt": "now", "body": "Human note"}]
    assert out["review_comments"][0]["author"] == "carol"
    assert (tmp_path / "plan-current.md").read_text() == f"{cc.PLAN_MARKER}\nplan"


def test_linear_issue_success_and_empty(cc, monkeypatch):
    monkeypatch.setattr(
        cc,
        "_linear_graphql",
        lambda q, k: {
            "issues": {
                "nodes": [
                    {
                        "id": "lin-1",
                        "identifier": "ABC-123",
                        "title": "Ticket",
                        "comments": {
                            "nodes": [
                                {
                                    "id": "c1",
                                    "body": "Comment",
                                    "createdAt": "now",
                                    "user": {"name": "Alice"},
                                }
                            ]
                        },
                    }
                ]
            }
        },
    )
    issue = cc._linear_issue("ABC-123", "key")
    assert issue["comments"][0]["body"] == "Comment"

    monkeypatch.setattr(cc, "_linear_graphql", lambda q, k: {"issues": {"nodes": []}})
    assert cc._linear_issue("ABC-404", "key") is None


def test_linear_issues_for_attachment_urls(cc, monkeypatch):
    calls = []

    def fake_graphql(query, key):
        calls.append(query["variables"]["url"])
        return {
            "attachmentsForURL": {
                "nodes": [
                    {
                        "issue": {
                            "id": "lin-1",
                            "identifier": "ABC-123",
                            "title": "Ticket",
                            "comments": {
                                "nodes": [
                                    {
                                        "id": "c1",
                                        "body": "Comment",
                                        "createdAt": "now",
                                        "user": {"name": "Alice"},
                                    }
                                ]
                            },
                        }
                    }
                ]
            }
        }

    monkeypatch.setattr(cc, "_linear_graphql", fake_graphql)
    issues = cc._linear_issues_for_attachment_urls(["https://github.com/o/r/pull/42"], "key")
    assert calls == ["https://github.com/o/r/pull/42"]
    assert issues[0]["id"] == "lin-1"
    assert issues[0]["comments"][0]["body"] == "Comment"


def test_linear_users_rich_and_fallback(cc, monkeypatch):
    monkeypatch.setattr(cc, "_linear_graphql", lambda q, k: {"users": {"nodes": [{"id": "u1"}]}})
    assert cc._linear_users("key") == [{"id": "u1"}]

    calls = []

    def fallback(query, key):
        calls.append(query["query"])
        return {"users": {"nodes": [] if len(calls) == 1 else [{"id": "u2"}]}}

    monkeypatch.setattr(cc, "_linear_graphql", fallback)
    assert cc._linear_users("key") == [{"id": "u2"}]


def test_collect_linear_without_key_uses_url_refs_only(cc, monkeypatch, tmp_path):
    pr = {
        "title": "ABC-123",
        "body": "https://linear.app/acme/issue/ABC-123/title",
        "issue_comments": [],
        "review_comments": [],
    }
    monkeypatch.setattr(cc, "_linear_issue", lambda *a, **kw: pytest.fail("no key"))
    out = cc._collect_linear(pr, "")
    assert out["tickets"][0]["identifier"] == "ABC-123"
    assert out["mention_map"] == {}
    assert (tmp_path / "linear-uuid.txt").read_text() == ""


def test_collect_linear_fetches_ticket_and_mention_map(cc, env, monkeypatch, tmp_path):
    env.setenv("QAILIFY_COMMENTER", "alice")
    pr = {
        "title": "ABC-123",
        "body": "https://linear.app/acme/issue/ABC-123/title",
        "author": {"login": "alice"},
        "issue_comments": [],
        "review_comments": [],
        "reviews": [],
    }
    monkeypatch.setattr(
        cc,
        "_linear_issue",
        lambda identifier, key: {
            "id": "lin-1",
            "identifier": identifier,
            "title": "Ticket",
            "description": "Spec",
            "url": "https://linear.app/acme/issue/ABC-123/title",
            "comments": [],
        },
    )
    monkeypatch.setattr(
        cc,
        "_linear_users",
        lambda key: [
            {
                "name": "Alice",
                "email": "alice@example.com",
                "url": "https://linear.app/acme/profiles/alice",
            }
        ],
    )
    out = cc._collect_linear(pr, "key")
    assert out["tickets"][0]["id"] == "lin-1"
    assert out["mention_map"] == {"alice": "https://linear.app/acme/profiles/alice"}
    assert (tmp_path / "linear-uuid.txt").read_text() == "lin-1"


def test_collect_linear_fetches_ticket_from_pr_attachment(cc, monkeypatch, tmp_path):
    pr = {
        "title": "No issue key here",
        "body": "",
        "url": "https://github.com/o/r/pull/42",
        "issue_comments": [],
        "review_comments": [],
        "reviews": [],
    }

    def fake_attachment_lookup(urls, key):
        assert urls == ["https://github.com/o/r/pull/42", "https://github.com/o/r/pull/42/"]
        return [
            {
                "id": "lin-1",
                "identifier": "ABC-123",
                "title": "Ticket",
                "url": "https://linear.app/acme/issue/ABC-123/title",
                "comments": [],
            }
        ]

    monkeypatch.setattr(
        cc,
        "_linear_issues_for_attachment_urls",
        fake_attachment_lookup,
    )
    monkeypatch.setattr(cc, "_linear_users", lambda key: [])
    out = cc._collect_linear(pr, "key")
    assert out["tickets"][0]["id"] == "lin-1"
    assert out["tickets"][0]["identifier"] == "ABC-123"
    assert (tmp_path / "linear-uuid.txt").read_text() == "lin-1"


def test_collect_linear_keeps_url_ref_when_api_has_no_issue(cc, monkeypatch):
    pr = {
        "title": "",
        "body": "https://linear.app/acme/issue/ABC-123/title",
        "issue_comments": [],
        "review_comments": [],
    }
    monkeypatch.setattr(cc, "_linear_issue", lambda identifier, key: None)
    monkeypatch.setattr(cc, "_linear_users", lambda key: [])
    out = cc._collect_linear(pr, "key")
    assert out["tickets"][0]["url"] == "https://linear.app/acme/issue/ABC-123"


def test_collect_linear_no_refs(cc, tmp_path):
    out = cc._collect_linear(
        {"title": "", "body": "", "issue_comments": [], "review_comments": []}, "key"
    )
    assert out["tickets"] == []
    assert (tmp_path / "linear-uuid.txt").read_text() == ""


def test_known_github_logins_includes_commenters_and_reviewers(cc, env):
    env.setenv("QAILIFY_COMMENTER", "trigger-user")
    out = cc._known_github_logins(
        {
            "author": {"login": "alice"},
            "issue_comments": [{"author": "bob"}],
            "review_comments": [{"author": "carol"}],
            "reviews": [{"author": {"login": "dave"}}],
        }
    )
    assert out == ["alice", "bob", "carol", "dave", "trigger-user"]


def test_resolve_linear_mentions_skips_users_without_profile_url(cc):
    assert cc._resolve_linear_mentions(["alice"], [{"email": "alice@example.com"}]) == {}


def test_resolve_linear_mentions_matches_display_name_without_trailing_digits(cc):
    out = cc._resolve_linear_mentions(
        ["FabianDaniel00"],
        [{"displayName": "Fabian Daniel", "url": "https://linear.app/acme/profiles/fabian"}],
    )
    assert out == {"FabianDaniel00": "https://linear.app/acme/profiles/fabian"}


def test_render_markdown_includes_core_context(cc):
    md = cc.render_markdown(
        {
            "pr": {
                "number": "42",
                "title": "Add feature",
                "url": "https://github.com/o/r/pull/42",
                "headRefName": "feat",
                "baseRefName": "main",
                "author": {"login": "alice"},
                "labels": [{"name": "feature"}],
                "body": "PR body",
                "files": [{"path": "app.py", "additions": 3, "deletions": 1}],
                "issue_comments": [{"author": "bob", "body": "Please test edge cases"}],
                "review_comments": [],
                "reviews": [],
                "diff": "+change",
                "diff_truncated": False,
            },
            "linear": {
                "tickets": [
                    {
                        "identifier": "ABC-123",
                        "title": "Ticket",
                        "description": "Spec",
                        "url": "https://linear.app/acme/issue/ABC-123/title",
                        "comments": [{"user": {"name": "Lin"}, "body": "Acceptance"}],
                    }
                ]
            },
        }
    )
    assert "Add feature" in md
    assert "app.py" in md
    assert "ABC-123 - Ticket" in md
    assert "Please test edge cases" in md
    assert "+change" in md


def test_render_markdown_empty_context_branches(cc):
    md = cc.render_markdown(
        {
            "pr": {
                "number": "1",
                "title": "",
                "author": {},
                "labels": [],
                "files": ["README.md"],
                "issue_comments": [],
                "review_comments": [],
                "reviews": [],
                "diff": "",
            },
            "linear": {"linked_refs": [{"identifier": "ABC-1"}], "tickets": []},
        }
    )
    assert "- README.md" in md
    assert "Linear references were found" in md
    assert "## PR Discussion\n- none" in md
    assert "## Reviews\n- none" in md


def test_collect_context_and_main_write_files(cc, env, monkeypatch, tmp_path):
    context_json = tmp_path / "context.json"
    context_md = tmp_path / "context.md"
    monkeypatch.setattr(cc, "CONTEXT_JSON_PATH", str(context_json))
    monkeypatch.setattr(cc, "CONTEXT_MD_PATH", str(context_md))
    monkeypatch.setattr(cc, "_collect_pr", lambda pr: {"number": pr, "title": "PR"})
    monkeypatch.setattr(cc, "_collect_linear", lambda pr, key: {"tickets": []})
    env.setenv("PR_NUMBER", "42")
    env.setenv("COMMAND", "plan")
    cc.main()
    assert json.loads(context_json.read_text())["pr"]["number"] == "42"
    assert "QAIlify Compact Context" in context_md.read_text()
