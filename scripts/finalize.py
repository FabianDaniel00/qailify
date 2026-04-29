"""Finalize a qailify run: stamp footer on success, post error on failure.

Dispatches on $COMMAND (plan | edit_plan | review). Review additionally uploads
screenshots, posts the full Linear report, and embeds images in the PR comment.
"""

from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys

from common import (
    PLAN_EDITS_MARKER,
    PLAN_FOOTER_MARKER,
    PLAN_MARKER,
    PLAN_REVIEWED_MARKER,
    PLAN_TOTALS_MARKER,
    cost_usd,
    elapsed_str,
    find_comment_by_marker,
    footer_block,
    get_comment_body,
    linearize_github_mentions,
    patch_comment,
    plan_edit_entry,
    plan_footer_block,
    plan_reviewed_block,
    post_comment,
    read_context_json,
    redact_sensitive_text,
    repo,
    run_id,
    run_url,
    strip_from_marker,
    strip_section,
    update_cumulative_cost,
)

PLAN_PRE_EDIT_PATH = "/tmp/qailify-plan-pre-edit.md"
PLAN_OUTPUT_PATH = "/tmp/qailify-plan.md"
PLAN_UPDATED_OUTPUT_PATH = "/tmp/qailify-plan-updated.md"
REVIEW_RESULTS_PATH = "/tmp/qailify-review-results.json"
LINEAR_REPORT_PATH = "/tmp/qailify-linear-report.md"
LINEAR_UUID_PATH = "/tmp/qailify-linear-issue-uuid.txt"
PR_REVIEW_REF_PATH = "/tmp/qailify-review-ref.md"


def _find_plan_comment() -> str:
    """Return the latest plan comment ID on this PR, or ''."""
    return find_comment_by_marker(os.environ["PR_NUMBER"], PLAN_MARKER, startswith=True)


def _read_file(path: str) -> str:
    with open(path) as f:
        return f.read().strip()


def _delete_duplicate_plan_comments(pr_number: str, keep_id: str) -> None:
    """Keep the freshly patched plan comment and remove older plan comments."""
    if not keep_id:
        return
    r = subprocess.run(
        [
            "gh",
            "api",
            f"repos/{repo()}/issues/{pr_number}/comments",
            "--paginate",
            "--jq",
            f'.[] | select(.body | contains("{PLAN_MARKER}")) | .id',
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(f"duplicate plan lookup failed: {(r.stderr or r.stdout).strip()}", file=sys.stderr)
        return
    for cid in r.stdout.strip().splitlines():
        cid = cid.strip()
        if cid and cid != keep_id:
            subprocess.run(
                ["gh", "api", "-X", "DELETE", f"repos/{repo()}/issues/comments/{cid}"],
                capture_output=True,
                text=True,
            )


def _patch_plan_from_file(status_id: str) -> bool:
    if not (status_id and os.path.exists(PLAN_OUTPUT_PATH)):
        return False
    body = _read_file(PLAN_OUTPUT_PATH)
    if not body.startswith(PLAN_MARKER):
        raise RuntimeError(f"{PLAN_OUTPUT_PATH} does not start with {PLAN_MARKER}")
    patch_comment(status_id, body)
    _delete_duplicate_plan_comments(os.environ["PR_NUMBER"], status_id)
    print(f"Patched generated plan onto status comment {status_id}")
    return True


def _patch_edit_plan_from_file(status_id: str) -> bool:
    if not os.path.exists(PLAN_UPDATED_OUTPUT_PATH):
        return False
    plan_id = _find_plan_comment()
    if not plan_id:
        print("no plan comment to patch from edit output")
        return False
    body = _read_file(PLAN_UPDATED_OUTPUT_PATH)
    if not body.startswith(PLAN_MARKER):
        raise RuntimeError(f"{PLAN_UPDATED_OUTPUT_PATH} does not start with {PLAN_MARKER}")
    patch_comment(plan_id, body)
    print(f"Patched updated plan onto {plan_id}")

    if status_id:
        plan_url = (
            f"https://github.com/{repo()}/pull/{os.environ['PR_NUMBER']}#issuecomment-{plan_id}"
        )
        commenter = os.environ.get("QAILIFY_COMMENTER", "")
        patch_comment(
            status_id,
            "<!-- qailify:status:done:v1 -->\n"
            "## 🧪 QAIlify — plan updated ✅\n\n"
            f"@{commenter} — I've revised the [QA plan]({plan_url}) per your instructions. "
            "Run `@qailify review` when ready.",
        )
    return True


def _status_comment_has_plan(status_id: str) -> bool:
    """Legacy guard: older prompts may already have patched the status comment."""
    if not status_id:
        return False
    try:
        return get_comment_body(status_id).startswith(PLAN_MARKER)
    except Exception as e:
        print(f"could not inspect status comment {status_id}: {e}", file=sys.stderr)
        return False


def _post_contract_error_and_exit(command: str, message: str) -> None:
    """Convert a prompt-output contract failure into the normal error comment."""
    previous = os.environ.get("CLAUDE_OUTPUT", "").strip()
    os.environ["CLAUDE_OUTPUT"] = f"{previous}\n{message}".strip() if previous else message
    print(message, file=sys.stderr)
    _post_error_and_exit(command)


def error_body(command: str, commenter: str, claude_output: str) -> str:
    reason = _error_reason(command, claude_output)
    parts = [
        "<!-- qailify:error:v1 -->\n",
        f"## ❌ QAIlify — error in `{command}`\n\n",
        f"Something went wrong. @{commenter}, see the [workflow logs]({run_url()}).\n",
        f"\n**Likely cause:** {reason}\n",
    ]
    if e := elapsed_str():
        parts.append(f"_Failed after {e}_\n")
    if claude_output:
        trunc = claude_output[:800] + ("…" if len(claude_output) > 800 else "")
        parts.append(f"\n**Last Claude message:**\n```\n{trunc}\n```\n")
    common_causes = (
        "missing `ANTHROPIC_API_KEY` secret"
        + (", app failed to start" if command == "review" else "")
        + ", or Claude hit the turn limit — if the latter, run the command again."
    )
    parts.append(f"\n> _Common causes: {common_causes}_")
    return "".join(parts) + footer_block(include_elapsed=False)


def _error_reason(command: str, claude_output: str) -> str:
    """Best-effort one-line reason for the user-facing error comment."""
    text = (claude_output or "").strip()
    lower = text.lower()
    if "anthropic_api_key" in lower or "api key" in lower or "authentication" in lower:
        return "Claude authentication failed; check the `ANTHROPIC_API_KEY` secret."
    if "rate limit" in lower or "429" in lower:
        return "Claude API rate limiting stopped the run."
    if "credit" in lower or "billing" in lower or "quota" in lower:
        return "Claude API billing or quota limits stopped the run."
    if "max turns" in lower or "turn limit" in lower or "too many turns" in lower:
        return "Claude hit the turn limit before finishing."
    if "timed out" in lower or "timeout" in lower:
        return "A command timed out before QAIlify could finish."
    if command == "review" and any(
        needle in lower
        for needle in (
            "app failed to start",
            "connection refused",
            "err_connection_refused",
            "econnrefused",
            "start_app_cmd",
            "npm error",
        )
    ):
        return "The app failed to start or was unreachable during the browser review."
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith(("```", "{", "}", "[")):
            return line[:180] + ("…" if len(line) > 180 else "")
    return "QAIlify did not receive a detailed error from Claude; check the workflow logs."


def _stamp_plan_initial_footer(status_id: str) -> None:
    """`@qailify plan` success: append the markered footer to the plan comment."""
    footer = plan_footer_block()
    if not footer:
        print("plan footer empty (no commenter/trigger/runtime) — skipping stamp")
        return
    try:
        existing = get_comment_body(status_id)
        patch_comment(status_id, existing + footer)
        print(f"Stamped plan footer on {status_id}")
    except Exception as e:
        print(f"plan footer stamp failed: {e}", file=sys.stderr)


def _append_plan_edit_entry() -> None:
    """`@qailify edit_plan` success: append a bullet to the plan comment's
    edit-history list, preserving the original `Triggered by …` line and the
    cumulative cost section, while dropping any prior `Last reviewed:` block
    (the plan body changed → that review is stale)."""
    entry = plan_edit_entry()
    if not entry:
        print("edit entry empty (no commenter/trigger) — skipping plan history update")
        return

    existing_footer = ""
    if os.path.exists(PLAN_PRE_EDIT_PATH):
        with open(PLAN_PRE_EDIT_PATH) as f:
            pre_body = f.read()
        if PLAN_FOOTER_MARKER in pre_body:
            existing_footer = pre_body[pre_body.index(PLAN_FOOTER_MARKER) :].rstrip()
            # Drop only the stale plan-reviewed section; keep plan-totals.
            existing_footer = strip_section(existing_footer, PLAN_REVIEWED_MARKER)
        else:
            print(
                f"pre-edit body has no {PLAN_FOOTER_MARKER} — legacy plan, "
                f"original trigger info unavailable"
            )
    else:
        print(
            f"no pre-edit capture at {PLAN_PRE_EDIT_PATH} — falling back to "
            f"empty footer (history starts here)"
        )

    if not existing_footer:
        existing_footer = (
            f"{PLAN_FOOTER_MARKER}\n_Original `@qailify plan` trigger info unavailable_"
        )

    if PLAN_EDITS_MARKER in existing_footer:
        # The edits section already exists — splice the new bullet in just
        # before any later marker (plan-reviewed or plan-totals) so the bullets
        # stay grouped together.
        idx = existing_footer.find(PLAN_EDITS_MARKER)
        next_idx = len(existing_footer)
        for nm in (PLAN_REVIEWED_MARKER, PLAN_TOTALS_MARKER):
            ni = existing_footer.find(nm, idx + len(PLAN_EDITS_MARKER))
            if 0 <= ni < next_idx:
                next_idx = ni
        edits_block = existing_footer[idx:next_idx].rstrip()
        rest = existing_footer[next_idx:].lstrip()
        edits_block += f"\n{entry}"
        updated_footer = existing_footer[:idx] + edits_block
        if rest:
            updated_footer += "\n\n" + rest
    else:
        updated_footer = existing_footer + f"\n\n{PLAN_EDITS_MARKER}\n**Edits:**\n{entry}"

    plan_id = _find_plan_comment()
    if not plan_id:
        print("no plan comment to update — skipping edit history append")
        return

    # If Claude left any of our markers behind, drop everything from the first
    # one onwards — finalize owns the entire footer region.
    current_body = strip_from_marker(get_comment_body(plan_id), PLAN_FOOTER_MARKER)

    new_body = f"{current_body}\n\n---\n{updated_footer}"
    patch_comment(plan_id, new_body)
    print(f"Appended edit entry to plan {plan_id}: {entry}")


def _stamp_review_link_on_plan(
    plan_id: str, linear_url: str | None, pr_comment_url: str | None, total_usd: float = 0.0
) -> None:
    """`@qailify review` success: stamp/refresh the `Last reviewed: …` link
    section on the plan comment. Links to Linear when available, otherwise to
    the PR review-reference comment. No-op if no plan comment exists.
    Surfaces who triggered the review, this run's runtime/cost, and the
    cumulative cost across the PR.
    """
    if not plan_id:
        print("no plan comment found — skipping review-link stamp")
        return
    if linear_url:
        link_url, link_label = linear_url, "QA review on Linear"
    elif pr_comment_url:
        link_url, link_label = pr_comment_url, "QA review on this PR"
    else:
        print("no review link available — skipping plan stamp")
        return

    block = plan_reviewed_block(link_url, link_label, total_usd=total_usd)
    if not block:
        return

    body = strip_section(get_comment_body(plan_id), PLAN_REVIEWED_MARKER)
    # `block` starts with `\n\n` — append after section-only strip so the
    # review section ends up before plan-totals (which we leave intact).
    if PLAN_TOTALS_MARKER in body:
        idx = body.find(PLAN_TOTALS_MARKER)
        head = body[:idx].rstrip()
        tail = body[idx:]
        new_body = f"{head}{block}\n\n{tail}"
    else:
        new_body = body + block
    patch_comment(plan_id, new_body)
    print(f"Stamped review link on plan {plan_id}: {link_url}")


def _stamp_simple_footer(status_id: str, label: str) -> None:
    """Append `footer_block()` to a status comment, swallowing failures."""
    footer = footer_block()
    if not (status_id and footer):
        return
    try:
        existing = get_comment_body(status_id)
        patch_comment(status_id, existing + footer)
        print(f"Stamped {label} footer on {status_id}")
    except Exception as e:
        print(f"{label} footer stamp failed: {e}", file=sys.stderr)


def _post_error_and_exit(command: str) -> None:
    """Patch the status comment (or post fresh) with the error body and exit 1."""
    status_id = os.environ.get("QAILIFY_STATUS_COMMENT_ID", "")
    body = error_body(
        command,
        os.environ["COMMENTER"],
        os.environ.get("CLAUDE_OUTPUT", "").strip(),
    )
    if status_id:
        patch_comment(status_id, body)
        print(f"Patched error onto status comment {status_id}")
    else:
        new_id = post_comment(os.environ["PR_NUMBER"], body)
        print(f"Posted new error comment {new_id}")
    sys.exit(1)


def finalize_simple() -> None:
    """plan + edit_plan finalisation. Both succeed by stamping a footer; the
    plan comment additionally accumulates an edit-history list across edit_plan
    runs and a running cumulative cost in the plan-totals section."""
    outcome = os.environ.get("OUTCOME", "failure")
    status_id = os.environ.get("QAILIFY_STATUS_COMMENT_ID", "")
    command = os.environ["COMMAND"]
    print(f"Finalize ({command}): outcome={outcome} status_id={status_id}")

    if outcome != "success":
        _post_error_and_exit(command)

    this_run = cost_usd()

    if command == "plan" and status_id:
        # Claude writes the plan body to /tmp; finalize owns GitHub patching.
        # If an older prompt already patched the comment, preserve that fallback.
        patched = False
        try:
            patched = _patch_plan_from_file(status_id)
        except RuntimeError as e:
            _post_contract_error_and_exit(command, str(e))
        if not patched and not _status_comment_has_plan(status_id):
            _post_contract_error_and_exit(
                command,
                f"Claude reported success but did not write {PLAN_OUTPUT_PATH}.",
            )
        _stamp_plan_initial_footer(status_id)
        update_cumulative_cost(status_id, this_run)
    elif command == "edit_plan":
        # Order: patch plan from the model output -> stamp the status pointer
        # -> rebuild plan-footer + plan-edits -> bump plan-totals.
        patched = False
        try:
            patched = _patch_edit_plan_from_file(status_id)
        except RuntimeError as e:
            _post_contract_error_and_exit(command, str(e))
        if not patched:
            _post_contract_error_and_exit(
                command,
                f"Claude reported success but did not write {PLAN_UPDATED_OUTPUT_PATH}.",
            )
        _stamp_simple_footer(status_id, "status-pointer")
        _append_plan_edit_entry()
        plan_id = _find_plan_comment()
        if plan_id:
            update_cumulative_cost(plan_id, this_run)
    else:
        print(f"unexpected command={command!r} — no footer stamp")


def _linear_graphql(query: dict, linear_api_key: str) -> dict:
    """POST a GraphQL query to Linear. Returns parsed `data` dict (empty on
    network error, timeout, or non-JSON response — caller falls back)."""
    try:
        r = subprocess.run(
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
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        print("Linear GraphQL timed out (>30s)", file=sys.stderr)
        return {}
    except Exception as e:
        print(f"Linear GraphQL invocation failed: {e}", file=sys.stderr)
        return {}
    try:
        return json.loads(r.stdout).get("data") or {}
    except Exception:
        print(f"Linear GraphQL returned non-JSON: {r.stdout[:200]}", file=sys.stderr)
        return {}


def _post_linear(
    report_body: str, issue_uuid: str, linear_api_key: str, pr_number: str
) -> str | None:
    """Upsert the Linear review comment. Returns the comment URL or None on
    any failure (caller falls back to PR-only comment + PR review-link)."""
    report_body = redact_sensitive_text(report_body)
    q = {"query": f'{{ issue(id: "{issue_uuid}") {{ comments {{ nodes {{ id body }} }} }} }}'}
    nodes = (_linear_graphql(q, linear_api_key).get("issue") or {}).get("comments", {}).get(
        "nodes"
    ) or []

    existing_id = None
    for n in nodes:
        body = n.get("body", "")
        if "<!-- qailify:review:v1 -->" in body or (
            f"[PR #{pr_number}]" in body and "🧪 QA Review" in body
        ):
            existing_id = n["id"]
            break

    if existing_id:
        mut = {
            "query": f'mutation {{ commentUpdate(id: "{existing_id}", '
            f"input: {{body: {json.dumps(report_body)}}}) "
            f"{{ success comment {{ url }} }} }}"
        }
        action = "commentUpdate"
    else:
        mut = {
            "query": f'mutation {{ commentCreate(input: {{issueId: "{issue_uuid}", '
            f"body: {json.dumps(report_body)}}}) "
            f"{{ success comment {{ url }} }} }}"
        }
        action = "commentCreate"

    result = _linear_graphql(mut, linear_api_key).get(action) or {}
    if result.get("success"):
        return (result.get("comment") or {}).get("url")
    print(f"Linear {action} failed (will fall back to PR-only)", file=sys.stderr)
    return None


def _upload_urls(upload_result: dict, destination: str) -> dict[str, str]:
    """Return one destination map from upload_all(), accepting older flat maps."""
    if not isinstance(upload_result, dict):
        return {}
    if "linear" in upload_result or "github" in upload_result:
        urls = upload_result.get(destination) or {}
        return urls if isinstance(urls, dict) else {}
    return upload_result if all(isinstance(v, str) for v in upload_result.values()) else {}


def _strip_plan_autogen_sections(body: str) -> str:
    """Remove QAIlify metadata/footer regions from a plan body."""
    for marker in (PLAN_FOOTER_MARKER, PLAN_EDITS_MARKER, PLAN_REVIEWED_MARKER, PLAN_TOTALS_MARKER):
        if marker in body:
            body = body[: body.index(marker)].rstrip()
    if body.endswith("\n\n---"):
        body = body[: -len("\n\n---")].rstrip()
    body = re.sub(r"\n---\n@[\s\S]*$", "", body).rstrip()
    lines = body.splitlines()
    if lines and lines[0].strip() == PLAN_MARKER:
        lines = lines[1:]
    return "\n".join(lines).strip()


ACCEPTANCE_RE = re.compile(r"\n### (?:✅\s*)?Acceptance\n(?P<body>.*?)(?=\n---\n|$)", re.S)


def _split_plan_and_acceptance(plan_body: str) -> tuple[str, list[str]]:
    clean = _strip_plan_autogen_sections(plan_body)
    m = ACCEPTANCE_RE.search("\n" + clean)
    if not m:
        return clean, [
            "All steps above pass.",
            "No unexpected console errors.",
            "No visual regressions on touched UI surfaces.",
        ]
    acceptance_text = m.group("body").strip()
    acceptance = []
    for line in acceptance_text.splitlines():
        line = line.strip()
        if line.startswith("- "):
            acceptance.append(line[2:].strip())
    plan_without_acceptance = ("\n" + clean)[: m.start()].strip()
    plan_without_acceptance = re.sub(
        r"^- \*\*Step", "- [x] **Step", plan_without_acceptance, flags=re.M
    )
    return plan_without_acceptance, acceptance or ["All steps above pass."]


def _status_label(status: str) -> str:
    status = (status or "").lower()
    if status in {"fail", "failed", "failure"}:
        return "❌ Fail"
    if status in {"warn", "warning"}:
        return "⚠️ Warning"
    return "✅ Pass"


def _acceptance_label(status: str) -> str:
    return "❌ Not met" if (status or "").lower() in {"not_met", "not met", "fail"} else "✅ Met"


def _summary_counts(payload: dict) -> tuple[int, int, int]:
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    if summary:
        return (
            int(summary.get("passed") or summary.get("pass") or 0),
            int(summary.get("failed") or summary.get("fail") or 0),
            int(summary.get("warnings") or summary.get("warn") or 0),
        )
    passed = failed = warnings = 0
    for item in payload.get("results") or []:
        status = (item.get("status") or "").lower()
        if status in {"fail", "failed", "failure"}:
            failed += 1
        elif status in {"warn", "warning"}:
            warnings += 1
        else:
            passed += 1
    return passed, failed, warnings


def _result_lines(results: list[dict]) -> list[str]:
    lines = []
    for item in results:
        step = item.get("step") or item.get("label") or "?"
        label = item.get("label") or f"Step {step}"
        if not str(label).lower().startswith("step") and not str(label).lower().startswith(
            "cross-browser"
        ):
            label = f"Step {label}"
        note = str(item.get("note") or item.get("evidence") or "").strip() or "No note provided."
        screenshot = item.get("screenshot") or ""
        suffix = f" 📸 {screenshot}" if screenshot else ""
        lines.append(
            f"- **{label}** — {_status_label(item.get('status', 'pass'))} — {note}{suffix}"
        )
        console_entries = item.get("console") or []
        if isinstance(console_entries, str):
            console_entries = [console_entries]
        for entry in console_entries:
            if entry:
                lines.append(f"  - **Console:** {entry}")
    return lines or ["- **Step ?** — ⚠️ Warning — No structured results were provided."]


def _acceptance_lines(payload: dict, plan_acceptance: list[str]) -> list[str]:
    supplied = payload.get("acceptance") or []
    if supplied:
        lines = []
        for item in supplied:
            criterion = str(item.get("criterion") or "").strip()
            evidence = str(item.get("evidence") or "").strip() or "No evidence provided."
            lines.append(
                f"- **{criterion}** — {_acceptance_label(item.get('status', 'met'))} — {evidence}."
            )
        return lines
    return [
        f"- **{criterion}** — ✅ Met — Covered by the executed review."
        for criterion in plan_acceptance
    ]


def _render_review_files_from_json(pr_number: str) -> bool:
    if not os.path.exists(REVIEW_RESULTS_PATH):
        return False
    with open(REVIEW_RESULTS_PATH) as f:
        payload = json.load(f)
    context = read_context_json()
    pr = context.get("pr") or {}
    linear = context.get("linear") or {}
    tickets = linear.get("tickets") or []
    ticket = next((t for t in tickets if t.get("id")), tickets[0] if tickets else {})
    issue_uuid = ticket.get("id", "")
    issue_url = ticket.get("url", "")

    plan_id = _find_plan_comment()
    plan_body = get_comment_body(plan_id) if plan_id else ""
    plan_for_report, plan_acceptance = _split_plan_and_acceptance(plan_body)
    passed, failed, warnings = _summary_counts(payload)
    summary_line = f"**{passed} passed / {failed} failed / {warnings} warnings**"

    pr_url = pr.get("url") or f"https://github.com/{repo()}/pull/{pr_number}"
    branch = pr.get("headRefName") or "unknown branch"
    commenter = os.environ.get("QAILIFY_COMMENTER", "")
    linear_body = "\n".join(
        [
            "<!-- qailify:review:v1 -->",
            f"## 🧪 QA Review — [PR #{pr_number}]({pr_url}) ({branch})",
            "",
            plan_for_report,
            "",
            "---",
            "### 📋 Results",
            *_result_lines(payload.get("results") or []),
            "",
            "---",
            "### ✅ Acceptance",
            *_acceptance_lines(payload, plan_acceptance),
            "",
            "---",
            "### 📊 Summary",
            summary_line,
            "",
            "---",
            f"Reviewed from [PR #{pr_number}]({pr_url}) · @{commenter} — ping me again with `@qailify review` after you push fixes.",
        ]
    )

    with open(LINEAR_UUID_PATH, "w") as f:
        f.write(issue_uuid)

    if issue_uuid:
        with open(LINEAR_REPORT_PATH, "w") as f:
            f.write(linear_body)
        with open(PR_REVIEW_REF_PATH, "w") as f:
            f.write(
                "<!-- qailify:review:v1 -->\n"
                "## 🧪 QAIlify — QA Review Complete\n\n"
                "---\n\n"
                "### 📊 Summary\n"
                f"{summary_line}\n\n"
                "---\n\n"
                f"Full report → [QA review on Linear]({issue_url})\n\n"
                f"@{commenter} — ping me again with `@qailify review` after you push fixes."
            )
    else:
        with open(LINEAR_REPORT_PATH, "w") as f:
            f.write("")
        with open(PR_REVIEW_REF_PATH, "w") as f:
            f.write(linear_body)
    print(f"Rendered review markdown from {REVIEW_RESULTS_PATH}")
    return True


def finalize_review() -> None:
    from upload_screenshots import SCREENSHOT_DIR, embed, upload_all

    outcome = os.environ.get("OUTCOME", "failure")
    status_id = os.environ.get("QAILIFY_STATUS_COMMENT_ID", "")
    pr_number = os.environ["PR_NUMBER"]
    linear_api_key = os.environ.get("LINEAR_API_KEY", "")
    git_token = os.environ.get("GITHUB_TOKEN_WRITE", "") or os.environ.get("GH_TOKEN", "")
    print(
        f"Finalize (review): outcome={outcome} status_id={status_id} "
        f"linear_key={'set' if linear_api_key else 'unset'}"
    )

    if outcome != "success":
        _post_error_and_exit("review")

    # New prompt contract: Claude writes compact JSON and finalize renders all
    # Markdown. Legacy prompt outputs are still supported by the file fallback.
    _render_review_files_from_json(pr_number)

    # Work out Linear routing before uploads. When Linear is the primary
    # destination, we skip GitHub screenshot upload unless Linear posting fails.
    linear_url = None
    context = read_context_json()
    linear_context = context.get("linear") or {}
    linked_refs = linear_context.get("linked_refs") or []
    tickets = linear_context.get("tickets") or []
    uuid_exists = os.path.exists(LINEAR_UUID_PATH)
    issue_uuid = ""
    if uuid_exists:
        with open(LINEAR_UUID_PATH) as f:
            issue_uuid = f.read().strip()
    report_exists = os.path.exists(LINEAR_REPORT_PATH)
    report_size = os.path.getsize(LINEAR_REPORT_PATH) if report_exists else 0
    linear_ready = bool(
        report_exists and report_size > 0 and uuid_exists and issue_uuid and linear_api_key
    )
    print(
        "Linear routing: "
        f"key={'set' if linear_api_key else 'unset'} "
        f"linked_refs={len(linked_refs)} tickets={len(tickets)} "
        f"uuid={'set' if issue_uuid else 'missing'} "
        f"report_exists={report_exists} report_size={report_size} "
        f"ready={linear_ready}"
    )

    # Upload screenshots (Linear CDN primary, git branch fallback).
    all_pngs = sorted(glob.glob(f"{SCREENSHOT_DIR}/step-*.png"))
    screenshot_names = [os.path.basename(p) for p in all_pngs]
    print(f"Screenshots to upload: {len(all_pngs)}")
    initial_git_token = "" if linear_ready else git_token
    upload_result = upload_all(repo(), pr_number, run_id(), linear_api_key, initial_git_token)
    linear_urls = _upload_urls(upload_result, "linear")
    github_urls = _upload_urls(upload_result, "github")
    pr_urls = {**linear_urls, **github_urls}
    print(
        "Screenshots uploaded: "
        f"linear={len(linear_urls)} github={len(github_urls)} "
        f"usable_for_pr={len(pr_urls)} / {len(all_pngs)}"
    )
    missing_linear = [fn for fn in screenshot_names if fn not in linear_urls]
    missing_pr = [fn for fn in screenshot_names if fn not in pr_urls]
    if missing_linear:
        print(f"Missing Linear screenshot URLs for: {missing_linear}")
    if missing_pr and not linear_ready:
        print(f"Missing PR screenshot URLs for: {missing_pr}")

    def artifact_note(missing: list[str]) -> str:
        return (
            f"\n\n_📁 Screenshots: [download from this GitHub Actions run]({run_url()})_"
            if missing
            else ""
        )

    # Bump the cumulative cost on the plan comment FIRST so the new total can
    # be threaded through every comment we stamp (PR + Linear + plan).
    plan_id = _find_plan_comment()
    new_total = update_cumulative_cost(plan_id, cost_usd()) if plan_id else 0.0
    footer = footer_block(total_usd=new_total)

    # Post the full report to Linear (if we have a ticket + key + report file).
    if linear_ready:
        with open(LINEAR_REPORT_PATH) as f:
            body = embed(f.read().strip(), linear_urls)
        # Strip marker — Linear renders HTML comments as visible text.
        body = (
            body.replace("<!-- qailify:review:v1 -->\n", "")
            .replace("<!-- qailify:review:v1 -->", "")
            .strip()
        )
        body = linearize_github_mentions(body + footer + artifact_note(missing_linear))
        print(f"Posting to Linear issue {issue_uuid}")
        linear_url = _post_linear(body, issue_uuid, linear_api_key, pr_number)
        print(f"Linear comment URL: {linear_url or 'not posted'}")
    elif linear_api_key and linked_refs:
        print("Linear API key is set but no resolved issue UUID/report is ready; using PR fallback")

    if linear_ready and not linear_url and git_token:
        print("Linear post failed; uploading screenshots to GitHub for PR fallback")
        github_upload = upload_all(repo(), pr_number, run_id(), "", git_token)
        github_urls.update(_upload_urls(github_upload, "github"))
        pr_urls = {**linear_urls, **github_urls}
        missing_pr = [fn for fn in screenshot_names if fn not in pr_urls]
        if missing_pr:
            print(f"Missing PR screenshot URLs for: {missing_pr}")

    # Post / update the PR comment.
    print(f"PR comment report exists: {os.path.exists(PR_REVIEW_REF_PATH)}")
    pr_comment_id = status_id
    pr_report_path = (
        LINEAR_REPORT_PATH
        if linear_ready and not linear_url and os.path.exists(LINEAR_REPORT_PATH)
        else PR_REVIEW_REF_PATH
    )
    if os.path.exists(pr_report_path):
        with open(pr_report_path) as f:
            body = embed(f.read().strip(), pr_urls)
        if linear_url:
            # Swap the ticket-page URL for the specific comment URL.
            body = re.sub(r"(?<=\()https://linear\.app/[^)#\s]+(?=\))", linear_url, body)
        body += footer + artifact_note(missing_pr)
        if status_id:
            patch_comment(status_id, body)
            print(f"Patched review result onto status comment {status_id} ({elapsed_str()})")
        else:
            pr_comment_id = post_comment(pr_number, body)
            print(f"Posted new review comment {pr_comment_id} ({elapsed_str()})")
    elif status_id and (footer or artifact_note(missing_pr)):
        try:
            existing = get_comment_body(status_id)
            patch_comment(status_id, existing + footer + artifact_note(missing_pr))
            print(f"Stamped footer onto status comment {status_id}")
        except Exception as e:
            print(f"status update failed: {e}", file=sys.stderr)

    # Stamp a `Last reviewed: …` link on the plan comment so the plan itself
    # points at the review (Linear comment if available, else this PR comment).
    pr_comment_url = (
        (f"https://github.com/{repo()}/pull/{pr_number}#issuecomment-{pr_comment_id}")
        if pr_comment_id
        else None
    )
    _stamp_review_link_on_plan(plan_id, linear_url, pr_comment_url, total_usd=new_total)


def main() -> None:
    cmd = os.environ["COMMAND"]
    if cmd == "review":
        finalize_review()
    else:
        finalize_simple()


if __name__ == "__main__":
    main()
