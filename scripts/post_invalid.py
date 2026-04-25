"""Post the "unknown / incomplete command" comment.

Triggered by `parse_command.py` returning command=invalid (unknown subcommand,
or `edit_plan` with no instructions). The previous trigger comment has already
been deleted by the time this runs, so the rejection notice is the only trace.

Re-running with a valid command will sweep this notice (see post_status.py).
"""

import os
import sys

from common import footer_block, post_comment, sweep_marker_comments


INVALID_MARKER = "<!-- qailify:invalid:v1 -->"

HELP = (
    "**Available commands:**\n"
    "- `@qailify plan [optional guidance]` — generate a QA plan from the PR diff.\n"
    "- `@qailify edit_plan <instructions>` — revise the existing plan "
    "(instructions are required).\n"
    "- `@qailify review` — execute the plan via Playwright."
)


def main() -> None:
    pr_number = os.environ["PR_NUMBER"]
    commenter = os.environ.get("COMMENTER", "")

    sweep_marker_comments(pr_number, INVALID_MARKER)

    body = (
        f"{INVALID_MARKER}\n"
        "## ❓ QAIlify — unknown command\n\n"
        f"@{commenter}, I didn't recognise that command "
        "(or required arguments were missing).\n\n"
        f"{HELP}"
        f"{footer_block(include_runtime=False)}"
    )
    new_id = post_comment(pr_number, body)
    print(f"Posted invalid-command comment {new_id}", file=sys.stderr)


if __name__ == "__main__":
    main()
