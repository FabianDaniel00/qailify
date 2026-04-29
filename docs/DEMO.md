# Demo walkthrough

Two demo PRs let you watch QAIlify do its thing against a real app, end-to-end.

## Prereqs

- [`docs/SETUP.md`](SETUP.md) completed — at minimum the workflow file plus the
  `ANTHROPIC_API_KEY` secret. Linear and the branded-comments App are optional.
- A Linear workspace with the GitHub integration active, and an issue to link (or
  skip Linear entirely — the bot will fall back to inlining the report on the PR).
- The demo app uses a fake login. Set:
  `app-login-prompt: "Sign in with email demo@qailify.dev and password qailify-demo."`
  in the QAIlify workflow.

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

For each branch, open a PR into `main`. The PR description and linked Linear
ticket are the bot's primary source of context — use the templates below
(or your own text, just keep them realistic). **Don't list the bugs in the
buggy PR's description** — part of the point is watching the bot find them.

If you want the Linear side of the demo, create the issue first, then
either paste its URL in the PR description **or** name the branch
`ABC-123-...` so Linear's GitHub integration auto-comments the issue link.
If you don't use Linear, the bot will still run and will inline the
review report on the PR itself.

---

### Templates — `demo/clean-feature` (the "all green" demo)

**Linear ticket**

- Title: `Clear completed todos in one click`
- Description:

  ```markdown
  Users accumulate a lot of done items in their list and want to tidy up in one
  click instead of deleting them one-by-one.

  ### Acceptance criteria

  - A "Clear completed" button appears below the todo list when at least one
    todo is marked done.
  - The button is hidden when there are no completed todos.
  - The button label shows the count that would be cleared, e.g.
    `Clear completed (3)`.
  - Clicking it removes only completed items; active items are untouched.
  - Keyboard-accessible; no a11y regressions on the existing list.
  - No visual regressions on the base layout.
  ```

**PR**

- Title: `feat: add 'Clear completed' button`
- Description:

  ````markdown
  ## Summary

  Adds a "Clear completed" button below the todo list, per ABC-123.

  ## Linked ticket

  ABC-123 — https://linear.app/<your-workspace>/issue/ABC-123

  ## Changes

  - `sample-app/components/TodoApp.tsx` — new `clearCompleted` handler and
    conditional button (only rendered when `completedCount > 0`).
  - `sample-app/app/globals.css` — styling for `.clear-completed`, consistent
    with the existing muted-button look.

  ## Test plan

  - [x] Walked through add → check → clear cycle locally.
  - [x] Confirmed the button hides again once the list has no completed items.
  - [x] Tabbed through with the keyboard; focus order unchanged on the rest.

  Ready for QA — run `@qailify plan`, then `@qailify review`.
  ````

---

### Templates — `demo/buggy-feature` (the "watch it find things" demo)

**Linear ticket**

- Title: `Add priority levels to todos`
- Description:

  ```markdown
  Users can't tell at a glance which todos are urgent and which can wait. We
  want a lightweight way to tag each todo with a priority and change it
  inline.

  ### Acceptance criteria

  - Each todo displays its priority as a visible chip: **low / normal / high**.
  - New todos default to `normal`.
  - Clicking the chip cycles through the priorities
    (`low → normal → high → low`).
  - The priority persists across reloads alongside the rest of the todo state.
  - **High** priority is visually distinguishable at a glance from the other
    two states.
  - Chip text must meet **WCAG AA** contrast in every priority state.
  - Chip must stay inside the todo row on narrow viewports (e.g. 375px);
    no horizontal overflow or clipped text.
  - Chip must be keyboard-operable and expose an accessible name that states
    both the todo and the current priority (so a screen reader can announce it).
  ```

  > Copy those acceptance criteria verbatim — they're what the plan will be
  > built against, and every planted bug maps to one of them.

**PR**

- Title: `feat: add todo priorities`
- Description:

  ````markdown
  ## Summary

  Adds a priority chip to each todo, per ABC-124. Clicking the chip cycles
  through low / normal / high.

  ## Linked ticket

  ABC-124 — https://linear.app/<your-workspace>/issue/ABC-124

  ## Changes

  - `sample-app/components/TodoApp.tsx` — adds the `Priority` type,
    `cyclePriority` handler, and the chip UI.
  - `sample-app/app/globals.css` — styles for `.priority-chip` and the three
    priority states.

  ## Test plan

  - [x] Chip renders for each seed todo.
  - [x] Looks fine on my laptop.

  Ready for QA.
  ````

  > Note: the thin "looks fine on my laptop" test plan is intentional — it's a
  > realistic PR from someone who skipped the cross-viewport and a11y checks.
  > That's exactly where QAIlify should earn its keep.

---

## Clean PR — the "all green" walkthrough

On the `demo/clean-feature` PR:

```
@qailify plan
```

Expected: a plan comment with ~5–8 steps covering:

- Login with the demo QA credentials before testing todos.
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
It should also note that review starts by logging in with the demo QA credentials.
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
- A console-error warning from the `cyclePriority` handler — the bot's page hook
  catches `console.error` calls and surfaces them in the step notes.

Re-request the review after fixing any issue locally, pushing, and commenting
`@qailify review` again.
