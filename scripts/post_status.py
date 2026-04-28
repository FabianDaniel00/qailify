"""Post (or reuse) the "working on it" status comment and export its ID.

Sweeps stale meta comments first (invalid / no-plan / error) — they're no
longer accurate once a valid trigger lands.
"""

import os
import sys
import time

from common import (
    find_comment_by_marker,
    footer_block,
    patch_comment,
    post_comment,
    run_url,
    sweep_stale_response_comments,
    write_github_env,
)

MESSAGES = {
    "plan": (
        "⏳ QAIlify is working on your plan…",
        "Analyzing the PR diff, description, and linked Linear ticket. "
        "I'll update this comment with the QA plan shortly.",
    ),
    "edit_plan": (
        "⏳ QAIlify is updating the plan…",
        "Applying your edit instructions — I'll update the plan comment above when done.",
    ),
    "review": (
        "⏳ QAIlify is running the QA review…",
        "Booting the app, spinning up Playwright, and working through "
        "the plan. I'll update this comment with the full report when done.",
    ),
}

REVIEW_MARKER = "<!-- qailify:review:v1 -->"
SPINNER_URL = (
    "https://raw.githubusercontent.com/FabianDaniel00/qailify/main/assets/qailify-spinner.svg"
)


def main() -> None:
    command = os.environ["COMMAND"]
    pr_number = os.environ["PR_NUMBER"]

    sweep_stale_response_comments(pr_number)

    title, detail = MESSAGES[command]
    marker = REVIEW_MARKER if command == "review" else "<!-- qailify:status:v1 -->"
    body = (
        f"{marker}\n"
        f'<img src="{SPINNER_URL}" width="18" height="18" alt="Loading" />\n\n'
        f"## {title}\n\n"
        f"{detail}\n\n"
        f"[View running workflow]({run_url()})"
        f"{footer_block(include_runtime=False)}"
    )

    # Review comments are reused across re-runs (find by marker, patch in place)
    # so we don't stack a fresh "working on it…" each time.
    existing = find_comment_by_marker(pr_number, REVIEW_MARKER) if command == "review" else ""
    if existing:
        patch_comment(existing, body)
        comment_id = existing
        print(f"Reusing review comment {comment_id}", file=sys.stderr)
    else:
        comment_id = post_comment(pr_number, body)
        print(f"Posted {command} comment {comment_id}", file=sys.stderr)

    write_github_env(
        QAILIFY_STATUS_COMMENT_ID=comment_id,
        QAILIFY_START_TIME=str(int(time.time())),
    )


if __name__ == "__main__":
    main()
