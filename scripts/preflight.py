"""Preflight check for `@qailify review` and `@qailify edit_plan`.

Both commands depend on an existing QA plan comment. If the plan is missing we
short-circuit — post a `<!-- qailify:no-plan:v1 -->` reply and skip Claude
entirely (no API spend, no booting the app).

Outputs:
  skip = "true"  → downstream steps must skip (Claude not invoked)
  skip = "false" → plan exists, proceed normally
"""

import os
import sys

from common import (
    find_comment_by_marker,
    footer_block,
    post_comment,
    sweep_marker_comments,
    write_github_output,
)


NO_PLAN_MARKER = "<!-- qailify:no-plan:v1 -->"
PLAN_MARKER = "<!-- qailify:plan:v1 -->"


def main() -> None:
    command = os.environ["COMMAND"]
    pr_number = os.environ["PR_NUMBER"]
    commenter = os.environ.get("COMMENTER", "")

    plan_id = find_comment_by_marker(pr_number, PLAN_MARKER, startswith=True)
    if plan_id:
        print(f"Plan comment {plan_id} exists — proceeding with {command}",
              file=sys.stderr)
        write_github_output(skip="false")
        return

    print(f"No plan comment found — short-circuiting {command}", file=sys.stderr)
    n = sweep_marker_comments(pr_number, NO_PLAN_MARKER)
    if n:
        print(f"Removed {n} prior no-plan comment(s)", file=sys.stderr)

    body = (
        f"{NO_PLAN_MARKER}\n"
        "## ⚠️ QAIlify — no QA plan found\n\n"
        f"@{commenter}, there's no QA plan on this PR yet. Run "
        f"`@qailify plan` first, then re-run `@qailify {command}`."
        f"{footer_block(include_runtime=False)}"
    )
    new_id = post_comment(pr_number, body)
    print(f"Posted no-plan comment {new_id}", file=sys.stderr)
    write_github_output(skip="true")


if __name__ == "__main__":
    main()
