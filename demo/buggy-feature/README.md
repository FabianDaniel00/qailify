# Demo: buggy-feature

A feature add that **deliberately ships with bugs** so you can watch `@qailify review`
flag them.
The sample app now starts behind a fake login (`demo@qailify.dev` /
`qailify-demo`) so QAIlify can exercise the `app-login-prompt` flow before
testing priorities.

Feature: each todo gets a **priority** (low / normal / high). Click the priority chip
to cycle through levels.

Intentional defects planted:

1. **Typo** — the cycle button's title/text says `"Priorty"` instead of `"Priority"`.
2. **Broken interaction** — `cyclePriority` uses `=` instead of `===` when picking the
   next level, so clicking the chip mutates local vars but doesn't update state. The UI
   never changes on click. Also logs `console.error` on every click — the bot's console
   hook catches it.
3. **Visual overflow** — the priority chip has `padding: 1rem 3rem`, pushing the row
   well beyond the card width on anything narrower than ~800px.
4. **Low contrast** — the `high` priority chip renders white text on a pale yellow
   background (`#fae8a8`), well below WCAG AA contrast.
5. **Incomplete accessible name** — the cycle button has no `aria-label` that includes
   the todo text and current priority; screen readers only get the bare chip text.

A correct `@qailify review` run should report **1 pass + 4+ fails/warns with screenshots**.
