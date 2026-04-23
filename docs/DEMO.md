# Demo walkthrough

Two demo PRs let you watch QAIlify do its thing against a real app, end-to-end.

## Prereqs

- [`docs/SETUP.md`](SETUP.md) completed (secrets + Claude GitHub app installed).
- A Linear workspace with the GitHub integration active, and an issue to link (or
  skip Linear entirely — the bot will fall back to inlining the report on the PR).

## Create the demo branches

```bash
# From the repo root on main:
scripts/setup-demo-branches.sh
```

This creates and pushes two branches:

- `demo/clean-feature` — adds a **"Clear completed"** button that works correctly.
- `demo/buggy-feature` — adds a **priority** feature that ships five deliberate
  defects (typo, broken interaction, layout overflow, low-contrast color, missing
  aria label).

## Open the PRs

For each branch, open a PR into `main`. If you want the Linear side of the demo:

1. Create a Linear issue: "_Add clear-completed button_" (for the clean PR) and
   "_Add todo priorities_" (for the buggy PR).
2. Paste the Linear issue URL somewhere in each PR description, **or** name the
   branch `ABC-123-add-clear-completed` so Linear's GitHub integration
   auto-comments the issue link.

## Clean PR — the "all green" walkthrough

On the `demo/clean-feature` PR:

```
@qailify plan
```

Expected: a plan comment with ~5–8 steps covering:

- Button hidden when no todos are completed.
- Button appears after marking a todo done.
- Clicking it removes only completed items.
- No visual regressions.
- Keyboard / a11y spot-check.

Then:

```
@qailify review
```

Expected on Linear: a report with all steps ✅, zero screenshots. On the PR: a
short "all green" reference comment linking to the Linear comment.

## Buggy PR — the "watch it find things" walkthrough

On the `demo/buggy-feature` PR:

```
@qailify plan
```

The plan should cover the priority cycling flow, visual layout, and accessibility.
Optionally refine:

```
@qailify edit_plan also verify the priority chip stays inside the todo card on a 375px viewport
```

Then:

```
@qailify review
```

Expected Linear report: **1 pass, 4+ fails/warns**, with screenshots for:

- The misaligned/overflowing priority chip.
- The unreadable white-on-yellow "high" chip.
- A before/after of clicking the chip (showing nothing changed).
- The typo `Priorty` in the title attribute / hover tooltip.

Re-request the review after fixing any issue locally, pushing, and commenting
`@qailify review` again.
