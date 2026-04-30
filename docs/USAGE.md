# Usage

Three commands. All triggered by a PR comment whose **first line** begins with
`@qailify` or `@qailify[bot]`. The trigger comment itself is deleted as soon as
the action picks it up — every QAIlify-posted comment carries a
`Triggered by @<user>: \`@qailify …\``
footer, so the original command is preserved without leaving the user's
comment in the thread.

## `@qailify plan [optional guidance]`

Generates a QA review plan.

- Input: compact context collected before Claude runs: PR title, description,
  files, diff, issue comments, review comments/reviews, and the linked Linear
  ticket title, description, and comments when `linear-api-key` is available.
- Optional trailing text is passed to Claude as extra guidance (e.g. focus,
  priorities, areas to skip). Example:
  ```
  @qailify plan focus on keyboard a11y and skip mobile viewports
  ```
- Output: a single PR comment, first line `<!-- qailify:plan:v1 -->`. The PR
  author is `@`-mentioned at the bottom.

Re-running `@qailify plan` **replaces** the existing plan in place (duplicates
are deleted).

## `@qailify edit_plan <instructions>`

Revises the existing plan comment in place.

- `<instructions>` is free-form; everything after `edit_plan ` is passed to the model.
- Output: the same plan comment, edited. No second comment. The asker is
  `@`-mentioned in the updated footer.

Manually editing the plan comment also works — the `<!-- qailify:plan:v1 -->`
marker is all `review` needs to locate it.

Examples:
```
@qailify edit_plan add a step to verify keyboard focus order
@qailify edit_plan drop the mobile viewport checks — this PR is desktop-only
@qailify edit_plan the Linear acceptance criteria changed, re-read the ticket
```

## `@qailify review`

Executes the plan.

- Boots a headless browser via Playwright MCP against the app under test.
- If `app-login-prompt` is configured, signs in first using those instructions.
- Walks every plan step; records pass / fail / warn; screenshots any anomaly.
- If `check-responsive: true`, re-walks the highest-risk steps at 375×667.
- If `browsers` lists more than one, takes a cross-browser visual pass after
  the primary run (Firefox / WebKit via CLI screenshots).
- Posts the **full report** (plan + results + screenshots) as a comment on the
  linked Linear ticket.
- Posts a **short reference comment** on the PR (first line:
  `<!-- qailify:review:v1 -->`) pointing at the Linear comment.
- No Linear ticket linked → full report is inlined on the PR.

Re-running updates the same Linear comment (and the same PR comment) so you
don't stack comments across iterations.

When posting to Linear, QAIlify converts known GitHub `@username` mentions into
Linear profile URLs so Linear renders native user mentions. If no confident
Linear user match is found, the GitHub `@username` is left untouched.

## Unknown / incomplete commands

Anything that isn't `plan`, `edit_plan <instructions>`, or `review` (e.g.
`@qailify foo`, or `@qailify edit_plan` with no instructions) is treated as
invalid:

- The trigger comment is deleted immediately.
- A single `<!-- qailify:invalid:v1 -->` reply is posted listing the available
  commands and `@`-mentioning whoever triggered it.
- The next valid trigger on the same PR sweeps that reply, so the rejection
  notice never piles up.

## Expected artifacts

After a full `plan → review` cycle:

- 1 PR comment: the plan (one per PR, edited over time).
- 1 PR comment: the review reference (or full report if no Linear). Updated in
  place on re-runs.
- 1 Linear comment on the linked issue: full report with inline screenshots for
  any fail/warn step. Updated in place on re-runs.

## Comment footers, edit history, and cost tracking

Every QAIlify-posted comment carries a footer with the trigger info, this
run's elapsed time, and this run's API cost. On top of that the **plan comment**
accumulates four independent metadata sections that grow as you work:

- **Triggered by** — the original `@qailify plan` line + initial cost.
- **Edits** — one bullet per `@qailify edit_plan` run with its trigger, time,
  and cost.
- **Last reviewed** — link to the most recent QA report (Linear comment when
  available, otherwise the PR review-reference comment), the user who triggered
  the review, and that run's runtime + API cost. Removed when
  `@qailify edit_plan` rewrites the plan body, since the prior review no longer
  applies.
- **Total API cost on this PR** — total spend across **every** QAIlify run on this PR
  (plan + every edit + every review). This visible line is omitted when it would
  duplicate the current run's API cost. The same total is also surfaced in final
  review comments only when it is positive and different from that run's API
  cost. Loading comments do not show the cumulative total.

Errors stack at most once: if Claude fails, finalize posts an error comment;
the next valid trigger sweeps it (along with any `<!-- qailify:invalid:v1 -->`
or `<!-- qailify:no-plan:v1 -->` reply) so the thread stays clean.

## Troubleshooting

| Symptom                                                  | Likely cause                                                                                   |
| -------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| No check run starts when you comment                     | Comment didn't start with `@qailify`, or workflow isn't on `main` yet.                         |
| QAIlify does not appear in `@` autocomplete              | GitHub controls App bot autocomplete. Install the App with the `qailify` slug, then type `@qailify` manually if it is not listed. |
| Plan posts but is generic / ignores the Linear ticket    | Linear auto-comment didn't fire, or `LINEAR_API_KEY` is invalid. Check the job logs.           |
| Review fails with `ECONNREFUSED`                         | `start-app-cmd` didn't bring up the app. Check the `app log` tail at the end of the review job. |
| Review skips all steps                                   | Plan body couldn't be parsed. Ensure the plan still has the `<!-- qailify:plan:v1 -->` marker. |
| Screenshots missing from Linear                          | Linear upload failed or no `LINEAR_API_KEY` was provided. Use the linked Actions artifact; PR fallback screenshots use the `qailify-screenshots` branch. |
| Comments post as `github-actions[bot]` despite App config | App-id or app-private-key invalid (revoked, malformed, expired). The action degrades to `github.token` automatically. Check the `app-token` step in the run logs to confirm. |
