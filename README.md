# QAIlify

Automated QA review for GitHub pull requests — powered by [Claude Code](https://code.claude.com/) +
[Playwright MCP](https://github.com/microsoft/playwright-mcp) + Linear.

Tag `@qailify` (or the installed App's `@qailify[bot]` handle) on a PR and the
bot reads the diff, the linked Linear ticket, and the discussion; drafts a
step-by-step QA plan; drives a real browser through that plan; and posts the
results — screenshots included — back to Linear and the PR. GitHub controls
whether installed App bots appear in `@` autocomplete; if QAIlify is not listed,
typing `@qailify` manually still works.

## The flow

```text
1. Open a PR. Linear auto-links the ticket.
2. Comment:  @qailify plan
   → bot posts a QA plan as a PR comment.
3. Refine:   edit the comment directly, OR
             @qailify edit_plan tighten the keyboard checks
4. Execute:  @qailify review
   → headless Chromium walks the plan, takes screenshots on anomalies,
     posts the full report on the Linear issue + a short ref on the PR.
5. Push a fix, re-run @qailify review. Repeat until green.
```

## Use it in your repo

QAIlify ships as a reusable GitHub Action. Add this workflow to any repo:

```yaml
# .github/workflows/qailify.yml
name: QAIlify
on:
  issue_comment:
    types: [created]

jobs:
  qailify:
    if: github.event.issue.pull_request != null && startsWith(github.event.comment.body, '@qailify')
    runs-on: ubuntu-latest
    permissions:
      contents: write
      pull-requests: write
      issues: write
    steps:
      - uses: actions/checkout@v4
      - uses: FabianDaniel00/qailify@v1
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
          linear-api-key:    ${{ secrets.LINEAR_API_KEY }}
          start-app-cmd:     ${{ secrets.START_APP_CMD }}
          app-login-prompt:  "Sign in with the QA test user before reviewing."
          # Optional — brand comments as your own GitHub App instead of github-actions[bot].
          # Composite actions still need app credentials to mint an installation token:
          # app-id:          ${{ secrets.QAILIFY_APP_ID }}
          # app-private-key: ${{ secrets.QAILIFY_APP_PRIVATE_KEY }}
```

Add the required Anthropic secret, plus optional Linear/app-start secrets as needed:

| Secret              | Required | What it does                                                          |
| ------------------- | :------: | --------------------------------------------------------------------- |
| `ANTHROPIC_API_KEY` |    ✅    | Drives the Claude model.                                              |
| `LINEAR_API_KEY`    |          | Posts the full QA report on the linked Linear issue. Optional.        |
| `START_APP_CMD`     |          | Shell command that boots your app. Optional — pass inline if not secret. |

See the full input list in [`action.yml`](action.yml).

## Repo layout

```
.
├── action.yml                          # composite action entry point
├── scripts/
│   ├── common.py                       # shared helpers (markers, cost, gh)
│   ├── parse_command.py                # parses "@qailify <cmd> <args>"
│   ├── collect_context.py              # compacts PR + Linear context before Claude
│   ├── preflight.py                    # short-circuit review/edit_plan if no plan
│   ├── post_status.py                  # "working on it" comment
│   ├── post_invalid.py                 # "unknown command" reply with help text
│   ├── upload_screenshots.py           # Linear CDN upload + git-branch fallback
│   ├── finalize.py                     # unified finalize for all 3 commands
│   ├── setup-dev.sh                    # install dev toolchain (venv + actionlint)
│   ├── lint.sh / format.sh / test.sh   # one-shot lint / format / test runners
│   └── setup-demo-branches.sh          # materializes the two demo PR branches
├── tests/                              # pytest suite (mocks gh / curl subprocesses)
├── prompts/                            # what the model is told to do
│   ├── plan.md
│   ├── edit-plan.md
│   └── review.md
├── mcp-config.json                     # Playwright MCP server
├── pyproject.toml                      # ruff + pytest + coverage config
├── requirements-dev.txt                # ruff / yamllint / pytest pins
├── .yamllint.yml                       # yamllint config
├── .markdownlint.jsonc                 # markdownlint config
├── sample-app/                         # tiny Next.js app the bot QAs in CI
├── demo/
│   ├── clean-feature/                  # diff for the "✅ all green" demo PR
│   └── buggy-feature/                  # diff for the "❌ find the bugs" demo PR
├── .github/workflows/
│   ├── qailify.yml                     # this repo dogfoods its own action
│   └── ci.yml                          # lint + tests on every PR
└── docs/
    ├── SETUP.md                        # secrets, Linear config, GitHub app install
    ├── USAGE.md                        # command reference
    └── DEMO.md                         # how to run the two demo PRs end-to-end
```

## Linting, formatting, and tests

CI runs four linters and the pytest suite on every PR via
[.github/workflows/ci.yml](.github/workflows/ci.yml):
**ruff** for Python (lint + format check), **yamllint** for YAML, **actionlint**
for the composite action and workflows, **markdownlint-cli2** for prose, and
**pytest + coverage** for the script logic (90% minimum coverage gate). The
test job runs across Python 3.10–3.13.

Three single commands cover everything locally:

```bash
scripts/setup-dev.sh   # one-time: create .venv with ruff/yamllint/pytest + actionlint binary
scripts/format.sh      # auto-fix everything fixable (ruff format + ruff --fix + markdownlint --fix)
scripts/lint.sh        # mirror CI lint: ruff check + ruff format --check + yamllint + actionlint + markdownlint
scripts/test.sh        # mirror CI tests: pytest with coverage report + 90% gate
```

`lint.sh` / `format.sh` run Ruff over both `scripts/` and `tests/` so local
checks match CI. They accept an optional tool name (`ruff`, `yamllint`,
`actionlint`, `markdown`); `test.sh` forwards extra args to pytest
(`scripts/test.sh -k strip_section`, etc.). Configs live in
[pyproject.toml](pyproject.toml) (ruff + pytest + coverage),
[.yamllint.yml](.yamllint.yml), and [.markdownlint.jsonc](.markdownlint.jsonc).

Toolchain prerequisites: `python3-venv`, `curl`, and `npx` (for
markdownlint-cli2). Everything else gets installed by `scripts/setup-dev.sh`.

## Model

All three commands run on **`claude-sonnet-4-6` with extended thinking**. Override
via the `model` input on the action.

## Quick start (this repo)

1. Follow [docs/SETUP.md](docs/SETUP.md) to add secrets + (optionally) the GitHub App.
2. `scripts/setup-demo-branches.sh` to push the two demo branches.
3. Open PRs and walk through [docs/DEMO.md](docs/DEMO.md).

## Releasing (maintainer)

Consumers reference QAIlify as `FabianDaniel00/qailify@v1`. To cut a new release:

1. Land changes on `main`.
2. Tag: `git tag -fa v1 -m "QAIlify v1.x"` (force-update so consumers pick up
   the latest fix on the `v1` line).
3. Push: `git push origin v1 --force`.
4. Optionally `gh release create v1.x.y --generate-notes` for a GitHub release.

Composite actions don't need a build step — `action.yml` at the repo root is
all GitHub needs to resolve `<owner>/<repo>@<tag>`.
