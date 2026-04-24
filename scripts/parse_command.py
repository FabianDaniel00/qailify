"""Parse the `@qailify <cmd> <args>` comment body and write GITHUB_OUTPUT."""

import os
import re

from common import write_github_output


def main() -> None:
    body = os.environ.get("BODY", "")
    m = re.match(r"\s*@qailify\s+(plan|edit_plan|review)\b\s*(.*)",
                 body, re.DOTALL | re.IGNORECASE)
    cmd, args = (m.group(1).lower(), m.group(2).strip()) if m else ("none", "")
    write_github_output(
        command=cmd,
        args=args,
        commenter=os.environ.get("COMMENTER", ""),
        pr_number=os.environ.get("PR_NUMBER", ""),
    )


if __name__ == "__main__":
    main()
