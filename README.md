# QAIlify

Automated QA review for GitHub pull requests, powered by [Claude Code](https://code.claude.com/)

- [Playwright MCP](https://github.com/microsoft/playwright-mcp) + Linear.

Tag `@qailify` on a PR, and the bot will plan and execute an end-to-end QA review of
your changes: it reads the PR diff, the linked Linear ticket, and the discussion so
far; drafts a step-by-step QA plan; then drives a real browser through that plan and
posts the results — screenshots included — back to Linear.

## The flow

```text
1. Open a PR. Linear auto-links the ticket it's associated with.
2. Comment:  @qailify plan
   → the bot posts a QA plan as a PR comment, mentions you.
3. Refine if needed (two options):
     • Edit the plan comment directly.
     • Or:  @qailify edit_plan tighten the keyboard-nav checks
       → the bot revises its own comment, mentions the asker.
4. When happy:  @qailify review
   → the bot spins up a Playwright browser against the app,
     runs every check, captures screenshots of anomalies,
     posts the full report on the linked Linear issue,
     and drops a short reference comment back on the PR.
5. Push a fix, re-run  @qailify review  — repeat until green.
```

## Model

All three commands run on **`claude-sonnet-4-6` with extended thinking**. The model
is pinned in [`.github/workflows/qailify.yml`](.github/workflows/qailify.yml).

## Repo layout

```
.
├── .github/
│   ├── workflows/qailify.yml        # dispatcher + plan/edit_plan/review jobs
│   └── qailify/
│       ├── mcp-config.json          # Playwright + Linear MCP servers
│       └── prompts/
│           ├── plan.md              # instructions for  @qailify plan
│           ├── edit-plan.md         # instructions for  @qailify edit_plan
│           └── review.md            # instructions for  @qailify review
├── sample-app/                      # Next.js Todo demo the bot QAs in CI
├── demo/
│   ├── clean-feature/               # diff for the "✅ all green" demo PR
│   └── buggy-feature/               # diff for the "❌ find the bugs" demo PR
├── scripts/
│   └── setup-demo-branches.sh       # creates demo/clean-feature + demo/buggy-feature
└── docs/
    ├── SETUP.md                     # secrets, Linear config, GitHub app install
    ├── USAGE.md                     # command reference + expected artifacts
    └── DEMO.md                      # how to run the two demo PRs end-to-end
```

## Quick start

1. **Install**: follow [docs/SETUP.md](docs/SETUP.md) to install the Claude GitHub app
   and set the `ANTHROPIC_API_KEY` + `LINEAR_API_KEY` secrets.
2. **Kick the tires**: run `scripts/setup-demo-branches.sh` and open the two resulting
   PRs (`demo/clean-feature`, `demo/buggy-feature`). Walk through the flow in
   [docs/DEMO.md](docs/DEMO.md).
3. **Adapt to your project**: fork `.github/workflows/qailify.yml` and replace the
   sample-app boot step with however your real app starts — either a local `npm start`
   or a `wait-on` against a preview-deployment URL.

See [docs/USAGE.md](docs/USAGE.md) for the command reference and expected output
shapes.

## Status

Early scaffolding — the three prompts and the workflow are wired up end-to-end, but
the bot has not been battle-tested yet. Expect to iterate on the prompts as you learn
what your team's reviewers care about. MCP package names and the Linear MCP in
particular may move; `mcp-config.json` is one line away from pointing at a different
server.
