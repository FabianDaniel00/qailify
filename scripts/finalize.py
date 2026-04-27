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
    patch_comment,
    plan_edit_entry,
    plan_footer_block,
    plan_reviewed_block,
    post_comment,
    repo,
    run_id,
    run_url,
    strip_from_marker,
    strip_section,
    update_cumulative_cost,
)

PLAN_PRE_EDIT_PATH = "/tmp/qailify-plan-pre-edit.md"


def _find_plan_comment() -> str:
    """Return the latest plan comment ID on this PR, or ''."""
    return find_comment_by_marker(os.environ["PR_NUMBER"], PLAN_MARKER, startswith=True)


def error_body(command: str, commenter: str, claude_output: str) -> str:
    parts = [
        "<!-- qailify:error:v1 -->\n",
        f"## ❌ QAIlify — error in `{command}`\n\n",
        f"Something went wrong. @{commenter}, see the [workflow logs]({run_url()}).\n",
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
    return "".join(parts) + footer_block()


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
        # Claude PATCHed the status comment with the plan body, so status_id
        # IS the plan comment now. Stamp footer first, then bump cumulative.
        _stamp_plan_initial_footer(status_id)
        update_cumulative_cost(status_id, this_run)
    elif command == "edit_plan":
        # Order: rebuild plan-footer + plan-edits (preserves prior plan-totals)
        # → then bump plan-totals so the new run is counted.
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

    # Upload screenshots (Linear CDN primary, git branch fallback).
    all_pngs = sorted(glob.glob(f"{SCREENSHOT_DIR}/step-*.png"))
    print(f"Screenshots to upload: {len(all_pngs)}")
    urls = upload_all(repo(), pr_number, run_id(), linear_api_key, git_token)
    print(f"Screenshots uploaded successfully: {len(urls)} / {len(all_pngs)}")
    missing = [os.path.basename(p) for p in all_pngs if os.path.basename(p) not in urls]
    if missing:
        print(f"Missing screenshot URLs for: {missing}")
    artifact_note = (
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
    linear_report = "/tmp/qailify-linear-report.md"
    linear_uuid_file = "/tmp/qailify-linear-issue-uuid.txt"
    linear_url = None
    linear_ready = (
        os.path.exists(linear_report)
        and os.path.getsize(linear_report) > 0
        and os.path.exists(linear_uuid_file)
        and linear_api_key
    )
    print(
        f"Linear report ready: {linear_ready} "
        f"(report_exists={os.path.exists(linear_report)}, "
        f"uuid_exists={os.path.exists(linear_uuid_file)}, "
        f"key={'set' if linear_api_key else 'unset'})"
    )
    if linear_ready:
        with open(linear_uuid_file) as f:
            issue_uuid = f.read().strip()
        with open(linear_report) as f:
            body = embed(f.read().strip(), urls)
        # Strip marker — Linear renders HTML comments as visible text.
        body = (
            body.replace("<!-- qailify:review:v1 -->\n", "")
            .replace("<!-- qailify:review:v1 -->", "")
            .strip()
        )
        body += footer + artifact_note
        if issue_uuid:
            print(f"Posting to Linear issue {issue_uuid}")
            linear_url = _post_linear(body, issue_uuid, linear_api_key, pr_number)
            print(f"Linear comment URL: {linear_url}")

    # Post / update the PR comment.
    pr_report = "/tmp/qailify-review-ref.md"
    print(f"PR comment report exists: {os.path.exists(pr_report)}")
    pr_comment_id = status_id
    if os.path.exists(pr_report):
        with open(pr_report) as f:
            body = embed(f.read().strip(), urls)
        if linear_url:
            # Swap the ticket-page URL for the specific comment URL.
            body = re.sub(r"(?<=\()https://linear\.app/[^)#\s]+(?=\))", linear_url, body)
        body += footer + artifact_note
        if status_id:
            patch_comment(status_id, body)
            print(f"Patched review result onto status comment {status_id} ({elapsed_str()})")
        else:
            pr_comment_id = post_comment(pr_number, body)
            print(f"Posted new review comment {pr_comment_id} ({elapsed_str()})")
    elif status_id and (footer or artifact_note):
        try:
            existing = get_comment_body(status_id)
            patch_comment(status_id, existing + footer + artifact_note)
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
