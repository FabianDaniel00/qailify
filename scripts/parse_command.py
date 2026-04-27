"""Parse the `@qailify <cmd> <args>` comment body and write GITHUB_OUTPUT.

Outputs:
  command   plan | edit_plan | review | invalid | none
  args      whatever followed the command (stripped)
  trigger   the literal first line that contained `@qailify …` — used for the
            "Triggered by" footer in posted comments
  commenter / pr_number / effort — passthroughs
"""

import os
import re
import sys

from common import write_github_output

VALID_EFFORTS = {"low", "normal", "high"}
KNOWN_COMMANDS = {"plan", "edit_plan", "review"}


def _trigger_line(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if re.match(r"@qailify\b", stripped, re.IGNORECASE):
            return stripped
    return ""


def _parse(body: str) -> tuple[str, str]:
    m = re.match(r"\s*@qailify\b\s*(\S*)\s*(.*)", body, re.DOTALL | re.IGNORECASE)
    if not m:
        return "none", ""
    raw_cmd = m.group(1).lower()
    args = m.group(2).strip()

    if raw_cmd == "" and not args:
        return "invalid", ""
    if raw_cmd not in KNOWN_COMMANDS:
        return "invalid", args
    if raw_cmd == "edit_plan" and not args:
        return "invalid", ""
    return raw_cmd, args


def main() -> None:
    body = os.environ.get("BODY", "")
    command, args = _parse(body)
    trigger = _trigger_line(body)

    effort = (os.environ.get("EFFORT") or "normal").strip().lower()
    if effort not in VALID_EFFORTS:
        print(
            f"Invalid effort {effort!r} — expected one of "
            f"{sorted(VALID_EFFORTS)}. Falling back to 'normal'.",
            file=sys.stderr,
        )
        effort = "normal"

    write_github_output(
        command=command,
        args=args,
        trigger=trigger,
        commenter=os.environ.get("COMMENTER", ""),
        pr_number=os.environ.get("PR_NUMBER", ""),
        effort=effort,
    )


if __name__ == "__main__":
    main()
