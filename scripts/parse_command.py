"""Parse the `@qailify <cmd> <args>` comment body and write GITHUB_OUTPUT."""

import os
import re
import sys

from common import write_github_output


VALID_EFFORTS = {"low", "normal", "high"}


def main() -> None:
    body = os.environ.get("BODY", "")
    m = re.match(r"\s*@qailify\s+(plan|edit_plan|review)\b\s*(.*)",
                 body, re.DOTALL | re.IGNORECASE)
    cmd, args = (m.group(1).lower(), m.group(2).strip()) if m else ("none", "")

    effort = (os.environ.get("EFFORT") or "normal").strip().lower()
    if effort not in VALID_EFFORTS:
        print(f"Invalid effort {effort!r} — expected one of "
              f"{sorted(VALID_EFFORTS)}. Falling back to 'normal'.",
              file=sys.stderr)
        effort = "normal"

    write_github_output(
        command=cmd,
        args=args,
        commenter=os.environ.get("COMMENTER", ""),
        pr_number=os.environ.get("PR_NUMBER", ""),
        effort=effort,
    )


if __name__ == "__main__":
    main()
