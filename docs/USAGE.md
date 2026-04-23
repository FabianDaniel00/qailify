# Usage

Three commands. All triggered by a PR comment whose **first line** begins with
`@qailify`.

## `@qailify plan`

Generates a QA review plan.

- Input: the PR diff, title, description, all prior comments, and the linked Linear
  ticket (title, description, comments).
- Output: a single PR comment, the first line of which is
  `<!-- qailify:plan:v1 -->`. The PR author is `@`-mentioned at the bottom.

Re-running `@qailify plan` does **not** overwrite — it'll notice the existing plan
and skip. Use `@qailify edit_plan …` to revise.

## `@qailify edit_plan <instructions>`

Revises the existing plan comment in place.

- `<instructions>` is free-form. Everything after `edit_plan ` on the trigger
  comment is passed verbatim to Claude.
- Output: the same plan comment, edited. No second comment is posted; the asker is
  `@`-mentioned in the updated plan footer.

Manually editing the plan comment yourself also works — the `<!-- qailify:plan:v1 -->`
marker is all the bot needs to locate it on the next `review` run.

Examples:

```
@qailify edit_plan add a step to verify keyboard focus order
@qailify edit_plan drop the mobile viewport checks — this PR is desktop-only
@qailify edit_plan the acceptance criteria changed on the Linear ticket, re-read it
```

## `@qailify review`

Executes the plan.

- Boots a headless Chromium via Playwright MCP against the app under test (for this
  repo: `sample-app/` on `http://localhost:3000`; for your repo: whatever you wire
  the workflow up to).
- Walks every step in the plan; records pass / fail / warn; screenshots any anomaly.
- Posts the **full report** (plan + results + screenshots) as a comment on the
  linked Linear ticket.
- Posts a **short reference comment** on the PR (first line:
  `<!-- qailify:review:v1 -->`) pointing at the Linear comment.
- If no Linear ticket is linked, inlines the full report in the PR comment instead.

Re-run as many times as you like. Each run produces a fresh review comment.

## Expected artifacts

After a full run of `plan → review` on a PR, you should see:

- 1 PR comment: the plan (one per PR, edited over time).
- 1+ PR comments: one reference per `@qailify review` invocation.
- 1+ Linear comments on the linked issue: one full report per `@qailify review`
  invocation, each with inline screenshots for any fail/warn step.

## Troubleshooting

| Symptom                                                  | Likely cause                                                                                   |
| -------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| No check run starts when you comment                     | Comment didn't start with `@qailify`, or workflow isn't on the branch yet (merge to `main`).   |
| Plan posts but is generic / ignores the Linear ticket    | Linear auto-comment didn't fire, or `LINEAR_API_KEY` is invalid. Check the plan job logs.      |
| Review fails with `ECONNREFUSED localhost:3000`          | Sample app didn't start. Check the `sample-app log` tail printed at the end of the review job. |
| Review skips all steps as "skipped"                      | Plan body couldn't be parsed. Ensure the plan still has the `<!-- qailify:plan:v1 -->` marker. |
| Screenshots missing from Linear comment                  | `LINEAR_API_KEY` lacks attachment scope, or the MCP server doesn't support attachments yet.    |
