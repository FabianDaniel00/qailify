"""Collect compact PR and Linear context before Claude runs.

The goal is to keep Claude focused on planning/reviewing instead of spending
turns and tokens discovering repository metadata. This script is intentionally
best-effort: missing GitHub/Linear data should shrink context, not fail a run.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Any

from common import CONTEXT_JSON_PATH, PLAN_MARKER

CONTEXT_MD_PATH = "/tmp/qailify-context.md"
PLAN_CURRENT_PATH = "/tmp/qailify-plan-current.md"
LINEAR_UUID_PATH = "/tmp/qailify-linear-issue-uuid.txt"

DEFAULT_DIFF_LIMIT = 60_000
DEFAULT_BODY_LIMIT = 12_000

LINEAR_URL_RE = re.compile(
    r"https://linear\.app/([^/\s)>\]]+)/issue/([A-Z][A-Z0-9]+-\d+)(?:/[^\s)>\]]*)?",
    re.IGNORECASE,
)
ISSUE_ID_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
GITHUB_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")


def _trim(text: Any, limit: int = DEFAULT_BODY_LIMIT) -> str:
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + f"\n\n[truncated to {limit} characters]"


def _run(cmd: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", str(e))


def _gh_json(args: list[str], default: Any) -> Any:
    r = _run(["gh", *args], timeout=45)
    if r.returncode != 0:
        print(f"gh {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return default
    try:
        return json.loads(r.stdout)
    except Exception as e:
        print(f"gh {' '.join(args)} returned non-JSON: {e}", file=sys.stderr)
        return default


def _gh_text(args: list[str], default: str = "") -> str:
    r = _run(["gh", *args], timeout=45)
    if r.returncode != 0:
        print(f"gh {' '.join(args)} failed: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return default
    return r.stdout


def _flatten_pages(value: Any) -> list:
    if not isinstance(value, list):
        return []
    if value and all(isinstance(page, list) for page in value):
        return [item for page in value for item in page]
    return value


def _linear_graphql(query: dict, linear_api_key: str) -> dict:
    r = _run(
        [
            "curl",
            "-s",
            "-X",
            "POST",
            "https://api.linear.app/graphql",
            "-H",
            f"Authorization: {linear_api_key}",
            "-H",
            "Content-Type: application/json",
            "--data",
            json.dumps(query),
        ],
        timeout=30,
    )
    if r.returncode != 0:
        print(f"Linear GraphQL failed: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return {}
    try:
        payload = json.loads(r.stdout)
    except Exception:
        print(f"Linear GraphQL returned non-JSON: {r.stdout[:200]}", file=sys.stderr)
        return {}
    if payload.get("errors"):
        print(f"Linear GraphQL errors: {payload['errors']}", file=sys.stderr)
    return payload.get("data") or {}


def _body_of(item: dict) -> str:
    return item.get("body") or item.get("bodyText") or item.get("text") or ""


def _github_author(item: dict) -> str:
    user = item.get("user") or {}
    if isinstance(user, dict) and user.get("login"):
        return user["login"]
    author = item.get("author") or {}
    if isinstance(author, dict):
        return author.get("login", "")
    return ""


def _is_qailify_comment(body: str) -> bool:
    return "<!-- qailify:" in body


def _extract_linear_refs(text: str) -> list[dict[str, str]]:
    refs = []
    for workspace, identifier in LINEAR_URL_RE.findall(text or ""):
        refs.append(
            {
                "workspace": workspace,
                "identifier": identifier.upper(),
                "url": f"https://linear.app/{workspace}/issue/{identifier.upper()}",
            }
        )
    return refs


def _extract_issue_ids(text: str) -> list[str]:
    return [m.upper() for m in ISSUE_ID_RE.findall(text or "")]


def _dedupe_refs(refs: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = set()
    out = []
    for ref in refs:
        key = ref.get("identifier", "").upper()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(ref)
    return out


def _collect_pr(pr_number: str) -> dict:
    fields = "title,body,author,headRefName,baseRefName,url,labels,files,reviews"
    pr = _gh_json(["pr", "view", pr_number, "--json", fields], {})
    issue_comments = _gh_json(
        [
            "api",
            f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/{pr_number}/comments",
            "--paginate",
            "--slurp",
        ],
        [],
    )
    review_comments = _gh_json(
        [
            "api",
            f"repos/{os.environ['GITHUB_REPOSITORY']}/pulls/{pr_number}/comments",
            "--paginate",
            "--slurp",
        ],
        [],
    )
    issue_comments = _flatten_pages(issue_comments)
    review_comments = _flatten_pages(review_comments)
    diff_limit = int(os.environ.get("QAILIFY_CONTEXT_DIFF_LIMIT") or DEFAULT_DIFF_LIMIT)
    diff = _gh_text(["pr", "diff", pr_number])
    diff_truncated = len(diff) > diff_limit

    filtered_issue_comments = []
    plan_body = ""
    for comment in issue_comments if isinstance(issue_comments, list) else []:
        body = _body_of(comment)
        if body.startswith(PLAN_MARKER):
            plan_body = body
        if _is_qailify_comment(body):
            continue
        filtered_issue_comments.append(
            {
                "author": _github_author(comment),
                "createdAt": comment.get("created_at") or comment.get("createdAt") or "",
                "body": _trim(body),
            }
        )

    with open(PLAN_CURRENT_PATH, "w") as f:
        f.write(plan_body)

    return {
        "number": pr_number,
        "title": pr.get("title", ""),
        "body": _trim(pr.get("body", "")),
        "author": pr.get("author") or {},
        "headRefName": pr.get("headRefName", ""),
        "baseRefName": pr.get("baseRefName", ""),
        "url": pr.get("url", ""),
        "labels": pr.get("labels") or [],
        "files": pr.get("files") or [],
        "reviews": pr.get("reviews") or [],
        "issue_comments": filtered_issue_comments,
        "review_comments": [
            {
                "author": _github_author(c),
                "path": c.get("path", ""),
                "line": c.get("line") or c.get("original_line") or "",
                "body": _trim(c.get("body", "")),
            }
            for c in review_comments
            if isinstance(c, dict) and not _is_qailify_comment(c.get("body", ""))
        ],
        "diff": _trim(diff, diff_limit),
        "diff_truncated": diff_truncated,
        "plan_body_path": PLAN_CURRENT_PATH if plan_body else "",
    }


def _linear_issue(identifier: str, linear_api_key: str) -> dict | None:
    query = {
        "query": """
        query IssueByIdentifier($identifier: String!) {
          issues(filter: {identifier: {eq: $identifier}}, first: 1) {
            nodes {
              id
              identifier
              title
              description
              url
              comments(first: 50) {
                nodes {
                  id
                  body
                  createdAt
                  user { id name }
                }
              }
            }
          }
        }
        """,
        "variables": {"identifier": identifier},
    }
    nodes = (_linear_graphql(query, linear_api_key).get("issues") or {}).get("nodes") or []
    if not nodes:
        return None
    return _normalize_linear_issue(nodes[0])


def _normalize_linear_issue(issue: dict) -> dict:
    issue = dict(issue)
    comments = (issue.get("comments") or {}).get("nodes") or []
    issue["comments"] = [
        {
            "id": c.get("id", ""),
            "body": _trim(c.get("body", "")),
            "createdAt": c.get("createdAt", ""),
            "user": c.get("user") or {},
        }
        for c in comments
    ]
    return issue


def _linear_issues_for_attachment_urls(urls: list[str], linear_api_key: str) -> list[dict]:
    query = {
        "query": """
        query IssuesByAttachmentURL($url: String!) {
          attachmentsForURL(url: $url) {
            nodes {
              id
              issue {
                id
                identifier
                title
                description
                url
                comments(first: 50) {
                  nodes {
                    id
                    body
                    createdAt
                    user { id name }
                  }
                }
              }
            }
          }
        }
        """,
        "variables": {"url": ""},
    }
    issues = []
    seen = set()
    for url in urls:
        query["variables"]["url"] = url
        nodes = (_linear_graphql(query, linear_api_key).get("attachmentsForURL") or {}).get(
            "nodes"
        ) or []
        for node in nodes:
            issue = node.get("issue") if isinstance(node, dict) else None
            if not isinstance(issue, dict):
                continue
            key = issue.get("id") or issue.get("identifier")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            issues.append(_normalize_linear_issue(issue))
    return issues


def _linear_users(linear_api_key: str) -> list[dict]:
    rich_query = {
        "query": """
        query Users {
          users(first: 250) {
            nodes { id name displayName email url }
          }
        }
        """
    }
    users = (_linear_graphql(rich_query, linear_api_key).get("users") or {}).get("nodes") or []
    if users:
        return users

    fallback_query = {"query": "query Users { users(first: 250) { nodes { id name email } } }"}
    return (_linear_graphql(fallback_query, linear_api_key).get("users") or {}).get("nodes") or []


def _profile_slug(url: str) -> str:
    return (url or "").rstrip("/").split("/")[-1].lower()


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9-]", "", (text or "").lower().replace(" ", "-"))


def _identity_tokens(text: str) -> set[str]:
    compacted = _compact(text)
    alnum = re.sub(r"[^a-z0-9]", "", compacted)
    stripped_digits = re.sub(r"\d+$", "", alnum)
    tokens = {compacted, alnum}
    if len(stripped_digits) >= 5:
        tokens.add(stripped_digits)
    return {token for token in tokens if token}


def _known_github_logins(pr: dict) -> list[str]:
    logins = set()
    for value in (
        ((pr.get("author") or {}).get("login") or ""),
        os.environ.get("QAILIFY_COMMENTER", ""),
    ):
        if GITHUB_LOGIN_RE.match(value or ""):
            logins.add(value)
    for key in ("issue_comments", "review_comments"):
        for item in pr.get(key) or []:
            login = item.get("author", "")
            if GITHUB_LOGIN_RE.match(login):
                logins.add(login)
    for review in pr.get("reviews") or []:
        author = review.get("author") or {}
        login = author.get("login") if isinstance(author, dict) else ""
        if GITHUB_LOGIN_RE.match(login or ""):
            logins.add(login)
    return sorted(logins, key=str.lower)


def _resolve_linear_mentions(logins: list[str], users: list[dict]) -> dict[str, str]:
    mention_map = {}
    for login in logins:
        target_tokens = _identity_tokens(login)
        for user in users:
            url = user.get("url") or ""
            if not url:
                continue
            user_tokens = set()
            for name in (
                _profile_slug(url),
                (user.get("email") or "").split("@")[0],
                user.get("name") or "",
                user.get("displayName") or "",
            ):
                user_tokens.update(_identity_tokens(name))
            if target_tokens & user_tokens:
                mention_map[login] = url
                break
    return mention_map


def _pr_attachment_urls(pr: dict) -> list[str]:
    url = (pr.get("url") or "").strip()
    if not url:
        return []
    canonical = url.rstrip("/")
    urls = [canonical, f"{canonical}/"]
    return list(dict.fromkeys(u for u in urls if u))


def _ticket_identifier(ticket: dict) -> str:
    return str(ticket.get("identifier") or "").upper()


def _add_ticket(tickets: list[dict], ticket: dict) -> None:
    ticket_id = ticket.get("id")
    identifier = _ticket_identifier(ticket)
    for i, existing in enumerate(tickets):
        if ticket_id and existing.get("id") == ticket_id:
            tickets[i] = ticket
            return
        if identifier and _ticket_identifier(existing) == identifier:
            if ticket_id and not existing.get("id"):
                tickets[i] = ticket
            return
    tickets.append(ticket)


def _collect_linear(pr: dict, linear_api_key: str) -> dict:
    searchable_parts = [
        pr.get("title", ""),
        pr.get("body", ""),
        pr.get("headRefName", ""),
        pr.get("baseRefName", ""),
    ]
    searchable_parts.extend(c.get("body", "") for c in pr.get("issue_comments") or [])
    searchable_parts.extend(c.get("body", "") for c in pr.get("review_comments") or [])
    joined = "\n".join(searchable_parts)

    refs = _extract_linear_refs(joined)
    for identifier in _extract_issue_ids(joined):
        refs.append({"workspace": "", "identifier": identifier, "url": ""})
    refs = _dedupe_refs(refs)

    tickets = []
    users = []
    mention_map = {}
    if linear_api_key:
        unresolved_refs = []
        for ref in refs:
            issue = _linear_issue(ref["identifier"], linear_api_key)
            if issue:
                _add_ticket(tickets, issue)
            elif ref.get("url"):
                unresolved_refs.append(ref)
        for issue in _linear_issues_for_attachment_urls(_pr_attachment_urls(pr), linear_api_key):
            _add_ticket(tickets, issue)
        for ref in unresolved_refs:
            _add_ticket(tickets, ref)
        if tickets:
            users = _linear_users(linear_api_key)
            mention_map = _resolve_linear_mentions(_known_github_logins(pr), users)
    else:
        tickets = [ref for ref in refs if ref.get("url")]

    with open(LINEAR_UUID_PATH, "w") as f:
        f.write(next((ticket.get("id", "") for ticket in tickets if ticket.get("id")), ""))

    return {
        "linked_refs": refs,
        "tickets": tickets,
        "users": users,
        "mention_map": mention_map,
    }


def _label_names(labels: list) -> str:
    names = []
    for label in labels or []:
        if isinstance(label, dict):
            names.append(label.get("name", ""))
        else:
            names.append(str(label))
    return ", ".join(n for n in names if n) or "none"


def render_markdown(context: dict) -> str:
    pr = context.get("pr") or {}
    linear = context.get("linear") or {}
    files = pr.get("files") or []

    parts = [
        "# QAIlify Compact Context",
        "",
        "## Pull Request",
        f"- PR: #{pr.get('number', '')} {pr.get('title', '')}",
        f"- URL: {pr.get('url', '') or 'unknown'}",
        f"- Branch: {pr.get('headRefName', '')} -> {pr.get('baseRefName', '')}",
        f"- Author: @{(pr.get('author') or {}).get('login', '')}",
        f"- Labels: {_label_names(pr.get('labels') or [])}",
        "",
        "### PR Description",
        _trim(pr.get("body", "") or "(empty)"),
        "",
        "## Changed Files",
    ]
    if files:
        for f in files:
            if isinstance(f, dict):
                path = f.get("path") or f.get("filename") or ""
                additions = f.get("additions")
                deletions = f.get("deletions")
                parts.append(f"- {path} (+{additions}, -{deletions})")
            else:
                parts.append(f"- {f}")
    else:
        parts.append("- none reported")

    parts.extend(["", "## Linear"])
    tickets = linear.get("tickets") or []
    if tickets:
        for ticket in tickets:
            parts.extend(
                [
                    f"### {ticket.get('identifier', '')} - {ticket.get('title', '')}",
                    f"- URL: {ticket.get('url', '')}",
                    "",
                    "#### Description",
                    _trim(ticket.get("description", "") or "(empty)"),
                    "",
                    "#### Comments",
                ]
            )
            comments = ticket.get("comments") or []
            if comments:
                for comment in comments:
                    user = (comment.get("user") or {}).get("name", "unknown")
                    parts.append(f"- {user}: {_trim(comment.get('body', ''), 4000)}")
            else:
                parts.append("- none")
    elif linear.get("linked_refs"):
        parts.append("- Linear references were found, but no Linear API data was available.")
    else:
        parts.append("- none")

    parts.extend(["", "## PR Discussion"])
    comments = pr.get("issue_comments") or []
    if comments:
        for comment in comments:
            parts.append(f"- @{comment.get('author', '')}: {_trim(comment.get('body', ''), 4000)}")
    else:
        parts.append("- none")

    parts.extend(["", "## Reviews"])
    reviews = pr.get("reviews") or []
    review_comments = pr.get("review_comments") or []
    if reviews:
        for review in reviews:
            author = (review.get("author") or {}).get("login", "")
            body = _trim(review.get("body", ""), 3000)
            state = review.get("state", "")
            if body:
                parts.append(f"- @{author} ({state}): {body}")
    if review_comments:
        for comment in review_comments:
            loc = f"{comment.get('path', '')}:{comment.get('line', '')}".rstrip(":")
            parts.append(
                f"- @{comment.get('author', '')} on {loc}: {_trim(comment.get('body', ''), 3000)}"
            )
    if not reviews and not review_comments:
        parts.append("- none")

    parts.extend(
        [
            "",
            "## Diff",
            f"_Truncated: {'yes' if pr.get('diff_truncated') else 'no'}_",
            "",
            "```diff",
            pr.get("diff", "") or "(empty)",
            "```",
            "",
        ]
    )
    return "\n".join(parts)


def collect_context(pr_number: str, linear_api_key: str) -> dict:
    pr = _collect_pr(pr_number)
    context = {
        "command": os.environ.get("COMMAND", ""),
        "pr": pr,
        "linear": _collect_linear(pr, linear_api_key),
    }
    return context


def main() -> None:
    pr_number = os.environ["PR_NUMBER"]
    context = collect_context(pr_number, os.environ.get("LINEAR_API_KEY", ""))
    with open(CONTEXT_JSON_PATH, "w") as f:
        json.dump(context, f, indent=2)
    with open(CONTEXT_MD_PATH, "w") as f:
        f.write(render_markdown(context))
    print(f"Wrote {CONTEXT_MD_PATH} and {CONTEXT_JSON_PATH}")
    tickets = (context.get("linear") or {}).get("tickets") or []
    print(f"Linear tickets in context: {len(tickets)}")


if __name__ == "__main__":
    main()
