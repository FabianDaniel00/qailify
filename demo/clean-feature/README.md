# Demo: clean-feature

A small, well-behaved feature: **"Clear completed"** button that removes all done todos.
The sample app now starts behind a fake login (`demo@qailify.dev` /
`qailify-demo`) so QAIlify can exercise the `app-login-prompt` flow before
testing the todo feature.

Files replaced vs. `main`:

- `sample-app/components/TodoApp.tsx` — adds a conditional `Clear completed` button.
- `sample-app/app/globals.css` — adds a `.clear-completed` style, visually consistent
  with the existing design.

What a good QA plan should verify:

1. Button is hidden when no todos are completed.
2. Button appears when at least one todo is completed.
3. Clicking it removes only completed items; active items stay.
4. No visual regressions on the base layout.
5. Keyboard focus and aria labels still make sense.

This branch is the **expected "✅ all green"** baseline for a QAIlify review.
