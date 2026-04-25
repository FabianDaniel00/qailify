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
    elapsed_str,
    footer_block,
    get_comment_body,
    patch_comment,
    post_comment,
    repo,
    run_id,
    run_url,
)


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


def finalize_simple() -> None:
    """plan + edit_plan: on success just stamp footer onto status comment."""
    outcome = os.environ.get("OUTCOME", "failure")
    status_id = os.environ.get("QAILIFY_STATUS_COMMENT_ID", "")
    commenter = os.environ["COMMENTER"]
    command = os.environ["COMMAND"]
    print(f"Finalize ({command}): outcome={outcome} status_id={status_id}")

    if outcome == "success":
        footer = footer_block()
        if status_id and footer:
            try:
                existing = get_comment_body(status_id)
                patch_comment(status_id, existing + footer)
                print(f"Stamped footer on {status_id}: {footer.strip()}")
            except Exception as e:
                print(f"footer stamp failed: {e}", file=sys.stderr)
        else:
            print(f"skipped footer stamp (status_id={status_id!r} footer={footer!r})")
        return

    print(f"Posting error body (command={command})")
    body = error_body(command, commenter,
                      os.environ.get("CLAUDE_OUTPUT", "").strip())
    if status_id:
        patch_comment(status_id, body)
        print(f"Patched error onto status comment {status_id}")
    else:
        new_id = post_comment(os.environ["PR_NUMBER"], body)
        print(f"Posted new error comment {new_id}")
    sys.exit(1)


def _post_linear(report_body: str, issue_uuid: str, linear_api_key: str,
                 pr_number: str) -> str | None:
    """Upsert the Linear review comment. Returns the comment URL."""
    q = {"query": f'{{ issue(id: "{issue_uuid}") {{ comments {{ nodes {{ id body }} }} }} }}'}
    qr = subprocess.run(
        ["curl", "-s", "-X", "POST", "https://api.linear.app/graphql",
         "-H", f"Authorization: {linear_api_key}",
         "-H", "Content-Type: application/json",
         "--data", json.dumps(q)],
        capture_output=True, text=True, timeout=30,
    )
    try:
        nodes = ((json.loads(qr.stdout).get("data") or {})
                 .get("issue") or {}).get("comments", {}).get("nodes") or []
    except Exception:
        nodes = []

    existing_id = None
    for n in nodes:
        body = n.get("body", "")
        if ("<!-- qailify:review:v1 -->" in body
                or (f"[PR #{pr_number}]" in body and "🧪 QA Review" in body)):
            existing_id = n["id"]
            break

    if existing_id:
        mut = {"query": f'mutation {{ commentUpdate(id: "{existing_id}", '
                        f'input: {{body: {json.dumps(report_body)}}}) '
                        f'{{ success comment {{ url }} }} }}'}
        action = "commentUpdate"
    else:
        mut = {"query": f'mutation {{ commentCreate(input: {{issueId: "{issue_uuid}", '
                        f'body: {json.dumps(report_body)}}}) '
                        f'{{ success comment {{ url }} }} }}'}
        action = "commentCreate"

    lr = subprocess.run(
        ["curl", "-s", "-X", "POST", "https://api.linear.app/graphql",
         "-H", f"Authorization: {linear_api_key}",
         "-H", "Content-Type: application/json",
         "--data", json.dumps(mut)],
        capture_output=True, text=True, timeout=30,
    )
    try:
        result = (json.loads(lr.stdout).get("data") or {}).get(action) or {}
    except Exception:
        result = {}
    if result.get("success"):
        return (result.get("comment") or {}).get("url")
    print(f"Linear {action} failed: {lr.stdout[:500]}", file=sys.stderr)
    return None


def finalize_review() -> None:
    from upload_screenshots import SCREENSHOT_DIR, embed, upload_all

    outcome = os.environ.get("OUTCOME", "failure")
    status_id = os.environ.get("QAILIFY_STATUS_COMMENT_ID", "")
    commenter = os.environ["COMMENTER"]
    pr_number = os.environ["PR_NUMBER"]
    linear_api_key = os.environ.get("LINEAR_API_KEY", "")
    git_token = os.environ.get("GITHUB_TOKEN_WRITE", "") or os.environ.get("GH_TOKEN", "")
    print(f"Finalize (review): outcome={outcome} status_id={status_id} "
          f"linear_key={'set' if linear_api_key else 'unset'}")

    if outcome != "success":
        body = error_body("review", commenter, os.environ.get("CLAUDE_OUTPUT", "").strip())
        if status_id:
            patch_comment(status_id, body)
        else:
            post_comment(pr_number, body)
        sys.exit(1)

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
        if missing else ""
    )
    footer = footer_block()

    # Post the full report to Linear (if we have a ticket + key + report file).
    linear_report = "/tmp/qailify-linear-report.md"
    linear_uuid_file = "/tmp/qailify-linear-issue-uuid.txt"
    linear_url = None
    linear_ready = (os.path.exists(linear_report) and os.path.getsize(linear_report) > 0
                    and os.path.exists(linear_uuid_file) and linear_api_key)
    print(f"Linear report ready: {linear_ready} "
          f"(report_exists={os.path.exists(linear_report)}, "
          f"uuid_exists={os.path.exists(linear_uuid_file)}, "
          f"key={'set' if linear_api_key else 'unset'})")
    if linear_ready:
        with open(linear_uuid_file) as f:
            issue_uuid = f.read().strip()
        with open(linear_report) as f:
            body = embed(f.read().strip(), urls)
        # Strip marker — Linear renders HTML comments as visible text.
        body = (body.replace("<!-- qailify:review:v1 -->\n", "")
                     .replace("<!-- qailify:review:v1 -->", "").strip())
        body += footer + artifact_note
        if issue_uuid:
            print(f"Posting to Linear issue {issue_uuid}")
            linear_url = _post_linear(body, issue_uuid, linear_api_key, pr_number)
            print(f"Linear comment URL: {linear_url}")

    # Post / update the PR comment.
    pr_report = "/tmp/qailify-review-ref.md"
    print(f"PR comment report exists: {os.path.exists(pr_report)}")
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
            new_id = post_comment(pr_number, body)
            print(f"Posted new review comment {new_id} ({elapsed_str()})")
    elif status_id and (footer or artifact_note):
        try:
            existing = get_comment_body(status_id)
            patch_comment(status_id, existing + footer + artifact_note)
            print(f"Stamped footer onto status comment {status_id}")
        except Exception as e:
            print(f"status update failed: {e}", file=sys.stderr)


def main() -> None:
    cmd = os.environ["COMMAND"]
    if cmd == "review":
        finalize_review()
    else:
        finalize_simple()


if __name__ == "__main__":
    main()
