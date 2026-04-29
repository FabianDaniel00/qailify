"""Shared helpers for QAIlify scripts."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time

CONTEXT_JSON_PATH = "/tmp/qailify-context.json"
REDACTED_SECRET = "[redacted]"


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


_COST_USD_CACHE: float | None = None


def _read_cost_usd() -> float:
    """Parse this run's Claude API cost from claude-code-action's output JSON."""
    runner_temp = os.environ.get("RUNNER_TEMP", "/home/runner/work/_temp")
    path = os.path.join(runner_temp, "claude-execution-output.json")
    if not os.path.exists(path):
        print(f"cost: no file at {path}", file=sys.stderr)
        return 0.0
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as e:
        print(f"cost: read failed: {e}", file=sys.stderr)
        return 0.0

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
    cost = float(cost or 0)
    print(f"cost: ${cost:.4f}" if cost else "cost: (zero)", file=sys.stderr)
    return cost


def cost_usd() -> float:
    """This run's Claude API cost in USD as a float (0.0 if unavailable).
    Cached after first read so multi-call paths don't re-parse the JSON."""
    global _COST_USD_CACHE
    if _COST_USD_CACHE is None:
        _COST_USD_CACHE = _read_cost_usd()
    return _COST_USD_CACHE


def cost_str() -> str:
    """Formatted version of `cost_usd()`: '$X.XXXX' or ''."""
    c = cost_usd()
    return f"${c:.4f}" if c > 0 else ""


def total_cost_str(total_usd: float) -> str:
    """Formatted cumulative PR cost. Unlike cost_str(), zero is meaningful."""
    return f"${max(total_usd, 0.0):.4f}"


def total_cost_part(total_usd: float, *, current_usd: float | None = None) -> str:
    """Formatted cumulative PR cost snippet, or '' when it would be noise.

    We hide the cumulative total when it is zero, and when it renders to the
    same value as the API cost already shown in the same footer.
    """
    if total_usd <= 0:
        return ""
    if current_usd and current_usd > 0 and total_cost_str(total_usd) == cost_str_from(current_usd):
        return ""
    return f"Total API cost on this PR: {total_cost_str(total_usd)}"


def cost_str_from(cost: float) -> str:
    return f"${cost:.4f}" if cost > 0 else ""


PASSWORD_VALUE_RE = re.compile(
    r"(?i)(\b(?:password|passcode|passwd|pwd)\b(?!-)(?:\s*(?::|=|is|with|using)|\s+)\s*)"
    r"(`[^`\n]+`|\"[^\"\n]+\"|'[^'\n]+'|[^\s,;.)]+)"
)
PASSWORD_JSON_RE = re.compile(
    r"(?i)((?:\"|')?(?:password|passcode|passwd|pwd)(?:\"|')?\s*:\s*)"
    r"(`[^`\n]+`|\"[^\"\n]+\"|'[^'\n]+'|[^\s,;.)]+)"
)
PASSWORD_STOPWORDS = {
    "and",
    "or",
    "to",
    "for",
    "with",
    "is",
    "was",
    "are",
    "required",
    "needed",
}


def _strip_secret_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "`\"'":
        return value[1:-1]
    return value


def _redact_password_match(match: re.Match[str]) -> str:
    prefix, raw_value = match.group(1), match.group(2)
    value = _strip_secret_quotes(raw_value).strip()
    if not value or value.lower() in PASSWORD_STOPWORDS:
        return match.group(0)
    if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in "`\"'":
        return f"{prefix}{raw_value[0]}{REDACTED_SECRET}{raw_value[-1]}"
    return f"{prefix}{REDACTED_SECRET}"


def _login_password_values() -> set[str]:
    prompt = os.environ.get("QAILIFY_APP_LOGIN_PROMPT", "")
    values = set()
    for pattern in (PASSWORD_JSON_RE, PASSWORD_VALUE_RE):
        for match in pattern.finditer(prompt):
            value = _strip_secret_quotes(match.group(2)).strip()
            if value and value.lower() not in PASSWORD_STOPWORDS:
                values.add(value)
    return values


def redact_sensitive_text(text: str) -> str:
    """Redact login passwords before posting public/Linear comments."""
    if not text:
        return text
    redacted = PASSWORD_JSON_RE.sub(_redact_password_match, text)
    redacted = PASSWORD_VALUE_RE.sub(_redact_password_match, redacted)
    for value in sorted(_login_password_values(), key=len, reverse=True):
        if len(value) < 4:
            continue
        pattern = re.compile(
            rf"(?<![A-Za-z0-9_-]){re.escape(value)}(?![A-Za-z0-9_-])",
            re.IGNORECASE,
        )
        redacted = pattern.sub(REDACTED_SECRET, redacted)
    return redacted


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


def _runtime_parts(*, include_elapsed: bool = True) -> list[str]:
    parts = []
    if include_elapsed and (e := elapsed_str()):
        parts.append(f"Generated in {e}")
    if c := cost_str():
        parts.append(f"API cost: {c}")
    return parts


def footer_block(
    *,
    include_runtime: bool = True,
    include_elapsed: bool = True,
    total_usd: float | None = None,
) -> str:
    """Footer block stamped on QAIlify-posted comments.

    The trigger line (commenter + raw `@qailify …`) is always shown when
    available. `include_runtime` adds elapsed time + API cost — set False on
    the initial "working on it" post where neither is known yet.
    `total_usd=None` omits the cumulative line. A positive value appends the
    cumulative total unless it matches the API cost already shown here.
    """
    parts = []
    if t := trigger_str():
        parts.append(t)
    runtime_cost = cost_usd() if include_runtime else None
    if include_runtime:
        parts.extend(_runtime_parts(include_elapsed=include_elapsed))
    total_part = (
        total_cost_part(total_usd, current_usd=runtime_cost) if total_usd is not None else ""
    )
    if not parts and not total_part:
        return ""
    lines = []
    if parts:
        lines.append("_" + " · ".join(parts) + "_")
    if total_part:
        lines.append(f"_{total_part}_")
    return "\n\n---\n" + "\n".join(lines)


# Plan-comment-specific footer with markers so `@qailify edit_plan` can append
# an edit-history entry without losing the original `@qailify plan` trigger.
# Four separate sections so each can be added/refreshed/dropped independently:
#   plan-footer:   original `@qailify plan` trigger info (always present after plan)
#   plan-edits:    edit history list (grows with every `@qailify edit_plan`)
#   plan-reviewed: link to the latest review (added after `@qailify review`,
#                  dropped on `@qailify edit_plan` since the plan changed)
#   plan-totals:   cumulative API cost across every successful run on this PR
PLAN_FOOTER_MARKER = "<!-- qailify:plan-footer:v1 -->"
PLAN_EDITS_MARKER = "<!-- qailify:plan-edits:v1 -->"
PLAN_REVIEWED_MARKER = "<!-- qailify:plan-reviewed:v1 -->"
PLAN_TOTALS_MARKER = "<!-- qailify:plan-totals:v1 -->"
PLAN_MARKER = "<!-- qailify:plan:v1 -->"

# "Stale response" markers: meta-comments QAIlify owns end-to-end that should
# be cleared whenever a fresh trigger lands (a successful response replaces
# them). Includes the "we couldn't help you" replies and any prior error.
STALE_RESPONSE_MARKERS = (
    "<!-- qailify:invalid:v1 -->",
    "<!-- qailify:no-plan:v1 -->",
    "<!-- qailify:error:v1 -->",
)


def read_context_json(path: str = CONTEXT_JSON_PATH) -> dict:
    """Read the compact context file generated before Claude runs."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as e:
        print(f"context read failed: {e}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


GITHUB_MENTION_RE = re.compile(r"(?<![\w/])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)")


def linearize_github_mentions(text: str, context: dict | None = None) -> str:
    """Replace known GitHub @mentions with Linear profile URLs for Linear posts.

    Linear converts plain profile URLs in Markdown into native user mentions.
    Unknown users intentionally stay as GitHub @mentions.
    """
    context = context if context is not None else read_context_json()
    mention_map = (context.get("linear") or {}).get("mention_map") or {}
    if not isinstance(mention_map, dict) or not mention_map:
        return text
    normalized = {str(k).lower(): str(v) for k, v in mention_map.items() if v}

    def repl(match: re.Match[str]) -> str:
        login = match.group(1)
        if login.lower().startswith("qailify"):
            return match.group(0)
        return normalized.get(login.lower(), match.group(0))

    return GITHUB_MENTION_RE.sub(repl, text)


def plan_footer_block() -> str:
    """Markered footer used on the plan comment after `@qailify plan` succeeds."""
    parts = []
    if t := trigger_str():
        parts.append(t)
    parts.extend(_runtime_parts())
    if not parts:
        return ""
    return f"\n\n---\n{PLAN_FOOTER_MARKER}\n_" + " · ".join(parts) + "_"


def plan_reviewed_block(link_url: str, link_label: str, total_usd: float = 0.0) -> str:
    """Markered block stamped onto the plan comment after `@qailify review`.

    Renders as one line with the link, commenter, raw trigger, elapsed time,
    and this run's API cost. `total_usd` remains accepted for older callers,
    but the cumulative total is rendered by the plan-totals section only.
    """
    if not link_url:
        return ""
    commenter = os.environ.get("QAILIFY_COMMENTER", "").strip()
    trigger = os.environ.get("QAILIFY_TRIGGER", "").strip().replace("`", "")

    head = f"**Last reviewed:** [{link_label}]({link_url})"
    if commenter:
        head += f" by @{commenter}"
    if trigger:
        head += f" — `{trigger}`"

    runtime = _runtime_parts()
    body = head
    if runtime:
        body += " · _" + " · ".join(runtime) + "_"
    return f"\n\n{PLAN_REVIEWED_MARKER}\n{body}"


# ---- Plan-comment footer surgery -----------------------------------------
# The plan-comment footer is composed of independent marker-prefixed sections
# (plan-footer, plan-edits, plan-reviewed, plan-totals). These helpers slice
# the body precisely so each section can be added / refreshed / dropped on
# its own without disturbing the others.

ALL_SECTION_MARKERS = (
    PLAN_FOOTER_MARKER,
    PLAN_EDITS_MARKER,
    PLAN_REVIEWED_MARKER,
    PLAN_TOTALS_MARKER,
)


def strip_section(body: str, marker: str) -> str:
    """Remove just the named footer section from `body`.

    The section runs from `marker` to the next footer marker (or end of body).
    Subsequent sections are kept intact, joined back with a blank line.
    """
    idx = body.find(marker)
    if idx < 0:
        return body
    after = idx + len(marker)
    end = len(body)
    for nm in ALL_SECTION_MARKERS:
        if nm == marker:
            continue
        ni = body.find(nm, after)
        if 0 <= ni < end:
            end = ni
    head = body[:idx].rstrip()
    tail = body[end:].lstrip()
    if head and tail:
        return f"{head}\n\n{tail}"
    if head and head.endswith("\n\n---") and not tail:
        # Section was the only footer content — drop the dangling separator.
        head = head[: -len("\n\n---")].rstrip()
    return head or tail


def strip_from_marker(body: str, marker: str) -> str:
    """Drop everything from `marker` to end of `body` (and the dangling
    `\\n\\n---` separator above it). Used when the entire footer region is
    being rebuilt.
    """
    if marker not in body:
        return body
    body = body[: body.index(marker)].rstrip()
    if body.endswith("\n\n---"):
        body = body[: -len("\n\n---")].rstrip()
    return body


PLAN_TOTALS_PATTERN = re.compile(
    rf"{re.escape(PLAN_TOTALS_MARKER)}\s*\n"
    rf"(?:<!--\s*qailify:plan-total-usd:\s*([0-9.]+)\s*-->\s*)?"
    rf"(?:_Total API cost on this PR: \$([0-9.]+)_)?"
)


def read_cumulative_cost(body: str) -> float:
    """Parse the plan-totals cumulative cost from a plan-comment body."""
    if not body:
        return 0.0
    m = PLAN_TOTALS_PATTERN.search(body)
    if not m:
        return 0.0
    try:
        return float(next(value for value in m.groups() if value))
    except ValueError:
        return 0.0
    except StopIteration:
        return 0.0


def plan_totals_block(total_usd: float, current_usd: float = 0.0) -> str:
    """Plan-totals storage block, with a visible line only when useful."""
    block = f"{PLAN_TOTALS_MARKER}\n<!-- qailify:plan-total-usd: {total_usd:.4f} -->"
    if total_part := total_cost_part(total_usd, current_usd=current_usd):
        block += f"\n_{total_part}_"
    return block


def update_cumulative_cost(plan_id: str, increment_usd: float) -> float:
    """Bump the plan comment's plan-totals section by `increment_usd`.

    Returns the new total. No-op (returns 0.0) if `plan_id` is empty. If
    `increment_usd` is 0 we still return the current total so callers can
    surface it without an extra read.
    """
    if not plan_id:
        return 0.0
    body = get_comment_body(plan_id)
    current_usd = max(increment_usd, 0.0)
    total = read_cumulative_cost(body) + current_usd
    if total <= 0:
        return 0.0
    new_block = plan_totals_block(total, current_usd=current_usd)
    if PLAN_TOTALS_PATTERN.search(body):
        new_body = PLAN_TOTALS_PATTERN.sub(new_block, body, count=1)
    else:
        new_body = body.rstrip() + f"\n\n{new_block}"
    if new_body != body:
        patch_comment(plan_id, new_body)
    return total


def current_cumulative_cost(pr_number: str) -> float:
    """Read the current cumulative cost from the latest plan comment on a PR."""
    if not pr_number:
        return 0.0
    plan_id = find_comment_by_marker(pr_number, PLAN_MARKER, startswith=True)
    if not plan_id:
        return 0.0
    try:
        return read_cumulative_cost(get_comment_body(plan_id))
    except Exception as e:
        print(f"cost: failed reading cumulative total from plan {plan_id}: {e}", file=sys.stderr)
        return 0.0


def plan_edit_entry() -> str:
    """One bullet for the plan comment's edit history, or ''."""
    commenter = os.environ.get("QAILIFY_COMMENTER", "").strip()
    trigger = os.environ.get("QAILIFY_TRIGGER", "").strip().replace("`", "")
    if not commenter and not trigger:
        return ""
    line = (
        f"- @{commenter}: `{trigger}`"
        if commenter and trigger
        else f"- `{trigger}`"
        if trigger
        else f"- @{commenter}"
    )
    if runtime := " · ".join(_runtime_parts()):
        line += f" · {runtime}"
    return line


def _gh_input_json(body: str) -> str:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump({"body": redact_sensitive_text(body)}, f)
        return f.name


def patch_comment(comment_id: str, body: str) -> None:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        [
            "gh",
            "api",
            "-X",
            "PATCH",
            f"repos/{repo()}/issues/comments/{comment_id}",
            "--input",
            tmp,
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()


def post_comment(pr_number: str, body: str) -> str:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments", "--input", tmp, "--jq", ".id"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()
    return r.stdout.strip()


def find_comment_by_marker(pr_number: str, marker: str, *, startswith: bool = False) -> str:
    """Return the latest PR comment ID matching `marker`, or '' on no match.

    `startswith=True` is the right choice for primary content markers like
    `<!-- qailify:plan:v1 -->` that anchor the start of the body. The default
    `contains` matches anywhere — fine for meta markers (invalid, no-plan)
    that are guaranteed to be at the top in our own comments.
    """
    op = "startswith" if startswith else "contains"
    r = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{repo()}/issues/{pr_number}/comments",
            "--paginate",
            "--jq",
            f'[.[] | select(.body | {op}("{marker}"))] | last | .id // empty',
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(
            f"comment lookup failed for {marker}: {(r.stderr or r.stdout).strip()}", file=sys.stderr
        )
        return ""
    return r.stdout.strip()


def sweep_stale_response_comments(pr_number: str) -> None:
    """Delete every prior `qailify:invalid|no-plan|error` comment on the PR.

    Called by every "first response" path (post_status / post_invalid /
    preflight) so a fresh trigger always supersedes the previous run's
    transient meta-replies. Idempotent: silently no-op when there's nothing
    to sweep.
    """
    for marker in STALE_RESPONSE_MARKERS:
        n = sweep_marker_comments(pr_number, marker)
        if n:
            print(f"Removed {n} prior {marker} comment(s)", file=sys.stderr)


def sweep_marker_comments(pr_number: str, marker: str) -> int:
    """Delete every PR comment whose body contains `marker`. Returns the number
    deleted. Used to keep meta-comments (`qailify:invalid:v1`, `qailify:no-plan:v1`)
    from stacking across reruns."""
    r = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{repo()}/issues/{pr_number}/comments",
            "--paginate",
            "--jq",
            f'.[] | select(.body | contains("{marker}")) | .id',
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(f"sweep query failed for {marker}: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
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
        ["gh", "api", "-X", "DELETE", f"repos/{repo()}/issues/comments/{comment_id}"],
        capture_output=True,
        text=True,
    )
    if r.returncode == 0:
        return True
    print(f"delete comment {comment_id} failed: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
    return False


def get_comment_body(comment_id: str) -> str:
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/comments/{comment_id}"],
        capture_output=True,
        text=True,
        check=True,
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
