"""Post (or reuse) the "working on it" status comment and export its ID.

Sweeps stale meta comments first (`qailify:invalid:v1`, `qailify:no-plan:v1`)
— they're no longer accurate once a valid trigger lands.
"""

import os
import subprocess
import sys
import time

from common import (
    footer_block,
    post_comment,
    patch_comment,
    repo,
    run_url,
    sweep_marker_comments,
    write_github_env,
)


MESSAGES = {
    "plan": ("⏳ QAIlify is working on your plan…",
             "Analyzing the PR diff, description, and linked Linear ticket. "
             "I'll update this comment with the QA plan shortly."),
    "edit_plan": ("⏳ QAIlify is updating the plan…",
                  "Applying your edit instructions — I'll update the plan "
                  "comment above when done."),
    "review": ("⏳ QAIlify is running the QA review…",
               "Booting the app, spinning up Playwright, and working through "
               "the plan. I'll update this comment with the full report when done."),
}

STALE_META_MARKERS = (
    "<!-- qailify:invalid:v1 -->",
    "<!-- qailify:no-plan:v1 -->",
)


def find_existing_review_comment(pr_number: str) -> str:
    """Review comments get reused across re-runs to avoid stacking."""
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments",
         "--paginate", "--jq",
         '[.[] | select(.body | contains("<!-- qailify:review:v1 -->"))] | last | .id // empty'],
        capture_output=True, text=True, check=True,
    )
    return r.stdout.strip()


def main() -> None:
    command = os.environ["COMMAND"]
    pr_number = os.environ["PR_NUMBER"]

    for marker in STALE_META_MARKERS:
        n = sweep_marker_comments(pr_number, marker)
        if n:
            print(f"Removed {n} prior {marker} comment(s)", file=sys.stderr)

    title, detail = MESSAGES[command]
    marker = "<!-- qailify:review:v1 -->" if command == "review" else "<!-- qailify:status:v1 -->"
    body = (
        f"{marker}\n"
        f"## {title}\n\n"
        f"{detail}\n\n"
        f"[View running workflow]({run_url()})"
        f"{footer_block(include_runtime=False)}"
    )

    if command == "review":
        existing = find_existing_review_comment(pr_number)
        if existing:
            patch_comment(existing, body)
            comment_id = existing
            print(f"Reusing review comment {comment_id}", file=sys.stderr)
        else:
            comment_id = post_comment(pr_number, body)
            print(f"Posted new review comment {comment_id}", file=sys.stderr)
    else:
        comment_id = post_comment(pr_number, body)
        print(f"Posted status comment {comment_id}", file=sys.stderr)

    write_github_env(
        QAILIFY_STATUS_COMMENT_ID=comment_id,
        QAILIFY_START_TIME=str(int(time.time())),
    )


if __name__ == "__main__":
    main()
