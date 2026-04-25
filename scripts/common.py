"""Shared helpers for QAIlify scripts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time


def repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def run_id() -> str:
    return os.environ.get("GITHUB_RUN_ID", "")


def run_url() -> str:
    return f"https://github.com/{repo()}/actions/runs/{run_id()}"


def elapsed_str() -> str:
    raw = os.environ.get("QAILIFY_START_TIME", "")
    if not raw:
        return ""
    elapsed = int(time.time()) - int(raw)
    return f"{elapsed // 60}m {elapsed % 60}s" if elapsed >= 60 else f"{elapsed}s"


_COST_CACHE: str | None = None


def _read_cost() -> str:
    runner_temp = os.environ.get("RUNNER_TEMP", "/home/runner/work/_temp")
    path = os.path.join(runner_temp, "claude-execution-output.json")
    if not os.path.exists(path):
        print(f"cost: no file at {path}", file=sys.stderr)
        return ""
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as e:
        print(f"cost: read failed: {e}", file=sys.stderr)
        return ""

    cost = 0.0
    if isinstance(data, list):
        cost = sum(i.get("cost_usd", 0) for i in data if isinstance(i, dict))
        if not cost:
            for i in reversed(data):
                if isinstance(i, dict) and i.get("total_cost_usd"):
                    cost = i["total_cost_usd"]
                    break
    elif isinstance(data, dict):
        cost = data.get("total_cost_usd") or data.get("cost_usd") or 0
    out = f"${cost:.4f}" if cost else ""
    print(f"cost: {out or '(zero)'}", file=sys.stderr)
    return out


def cost_str() -> str:
    """Total Claude API cost for this run, or ''. Cached after first read so
    multi-call paths (footer_block + plan_edit_entry, etc.) don't re-parse
    the JSON each time."""
    global _COST_CACHE
    if _COST_CACHE is None:
        _COST_CACHE = _read_cost()
    return _COST_CACHE


def trigger_str() -> str:
    r"""`Triggered by @<user>: \`@qailify …\`` snippet for footers, or ''."""
    commenter = os.environ.get("QAILIFY_COMMENTER", "").strip()
    trigger = os.environ.get("QAILIFY_TRIGGER", "").strip()
    if not commenter and not trigger:
        return ""
    if trigger:
        # Backticks in the trigger line would break inline-code rendering.
        safe = trigger.replace("`", "")
        return f"Triggered by @{commenter}: `{safe}`" if commenter else f"`{safe}`"
    return f"Triggered by @{commenter}"


def _runtime_parts() -> list[str]:
    parts = []
    if e := elapsed_str():
        parts.append(f"Generated in {e}")
    if c := cost_str():
        parts.append(f"API cost: {c}")
    return parts


def footer_block(*, include_runtime: bool = True) -> str:
    """Footer block stamped on QAIlify-posted comments.

    The trigger line (commenter + raw `@qailify …`) is always shown when
    available. `include_runtime` adds elapsed time + API cost — set False on
    the initial "working on it" post where neither is known yet.
    """
    parts = []
    if t := trigger_str():
        parts.append(t)
    if include_runtime:
        parts.extend(_runtime_parts())
    return ("\n\n---\n_" + " · ".join(parts) + "_") if parts else ""


# Plan-comment-specific footer with markers so `@qailify edit_plan` can append
# an edit-history entry without losing the original `@qailify plan` trigger.
# Three separate sections so each can be added/refreshed/dropped independently:
#   plan-footer:   original `@qailify plan` trigger info (always present after plan)
#   plan-edits:    edit history list (grows with every `@qailify edit_plan`)
#   plan-reviewed: link to the latest review (added after `@qailify review`,
#                  dropped on `@qailify edit_plan` since the plan changed)
PLAN_FOOTER_MARKER = "<!-- qailify:plan-footer:v1 -->"
PLAN_EDITS_MARKER = "<!-- qailify:plan-edits:v1 -->"
PLAN_REVIEWED_MARKER = "<!-- qailify:plan-reviewed:v1 -->"


def plan_footer_block() -> str:
    """Markered footer used on the plan comment after `@qailify plan` succeeds."""
    parts = []
    if t := trigger_str():
        parts.append(t)
    parts.extend(_runtime_parts())
    if not parts:
        return ""
    return f"\n\n---\n{PLAN_FOOTER_MARKER}\n_" + " · ".join(parts) + "_"


def plan_reviewed_block(link_url: str, link_label: str) -> str:
    """Markered block stamped onto the plan comment after `@qailify review`."""
    if not link_url:
        return ""
    commenter = os.environ.get("QAILIFY_COMMENTER", "").strip()
    line = f"**Last reviewed:** [{link_label}]({link_url})"
    if commenter:
        line += f" by @{commenter}"
    return f"\n\n{PLAN_REVIEWED_MARKER}\n{line}"


def plan_edit_entry() -> str:
    """One bullet for the plan comment's edit history, or ''."""
    commenter = os.environ.get("QAILIFY_COMMENTER", "").strip()
    trigger = os.environ.get("QAILIFY_TRIGGER", "").strip().replace("`", "")
    if not commenter and not trigger:
        return ""
    line = (f"- @{commenter}: `{trigger}`" if commenter and trigger
            else f"- `{trigger}`" if trigger
            else f"- @{commenter}")
    if runtime := " · ".join(_runtime_parts()):
        line += f" · {runtime}"
    return line


def _gh_input_json(body: str) -> str:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump({"body": body}, f)
        return f.name


def patch_comment(comment_id: str, body: str) -> None:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        ["gh", "api", "-X", "PATCH",
         f"repos/{repo()}/issues/comments/{comment_id}", "--input", tmp],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()


def post_comment(pr_number: str, body: str) -> str:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments",
         "--input", tmp, "--jq", ".id"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()
    return r.stdout.strip()


def find_comment_by_marker(pr_number: str, marker: str,
                           *, startswith: bool = False) -> str:
    """Return the latest PR comment ID matching `marker`, or '' on no match.

    `startswith=True` is the right choice for primary content markers like
    `<!-- qailify:plan:v1 -->` that anchor the start of the body. The default
    `contains` matches anywhere — fine for meta markers (invalid, no-plan)
    that are guaranteed to be at the top in our own comments.
    """
    op = "startswith" if startswith else "contains"
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments",
         "--paginate", "--jq",
         f'[.[] | select(.body | {op}("{marker}"))] | last | .id // empty'],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"comment lookup failed for {marker}: "
              f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return ""
    return r.stdout.strip()


def sweep_marker_comments(pr_number: str, marker: str) -> int:
    """Delete every PR comment whose body contains `marker`. Returns the number
    deleted. Used to keep meta-comments (`qailify:invalid:v1`, `qailify:no-plan:v1`)
    from stacking across reruns."""
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments",
         "--paginate", "--jq",
         f'.[] | select(.body | contains("{marker}")) | .id'],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"sweep query failed for {marker}: "
              f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return 0
    count = 0
    for cid in r.stdout.strip().splitlines():
        cid = cid.strip()
        if cid and delete_comment_safe(cid):
            count += 1
    return count


def delete_comment_safe(comment_id: str) -> bool:
    """DELETE an issue comment. Returns True on success; logs and returns False on
    failure (already deleted, missing permission, etc.) without raising."""
    r = subprocess.run(
        ["gh", "api", "-X", "DELETE",
         f"repos/{repo()}/issues/comments/{comment_id}"],
        capture_output=True, text=True,
    )
    if r.returncode == 0:
        return True
    print(f"delete comment {comment_id} failed: "
          f"{(r.stderr or r.stdout).strip()}", file=sys.stderr)
    return False


def get_comment_body(comment_id: str) -> str:
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/comments/{comment_id}"],
        capture_output=True, text=True, check=True,
    )
    return json.loads(r.stdout).get("body", "")


def write_github_env(**pairs: str) -> None:
    path = os.environ["GITHUB_ENV"]
    with open(path, "a") as f:
        for k, v in pairs.items():
            f.write(f"{k}={v}\n")


def write_github_output(**pairs: str) -> None:
    path = os.environ["GITHUB_OUTPUT"]
    with open(path, "a") as f:
        for k, v in pairs.items():
            if "\n" in v:
                f.write(f"{k}<<QAILIFY_EOF\n{v}\nQAILIFY_EOF\n")
            else:
                f.write(f"{k}={v}\n")
