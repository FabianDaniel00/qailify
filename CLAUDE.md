# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

QAIlify is a **reusable GitHub composite action** (no build artifact, no published npm package). Consumers reference it as `FabianDaniel00/qailify@v1` and trigger it by commenting `@qailify <cmd>` on a PR. The Python action scripts are covered by pytest with a 90% coverage gate in [.github/workflows/ci.yml](.github/workflows/ci.yml), and end-to-end behavior is validated by dogfooding through [.github/workflows/qailify.yml](.github/workflows/qailify.yml) on this repo's own PRs and demo branches.

`action.yml` at the repo root **is** the entry point — GitHub resolves `<owner>/<repo>@<tag>` directly to it. There is no compile step.

## Common commands

```bash
# YAML sanity-check the action / workflow before pushing
python3 -c "import yaml; yaml.safe_load(open('action.yml')); print('OK')"
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/qailify.yml')); print('OK')"

# One-shot install for everything below (creates .venv, installs ruff /
# yamllint / pytest, downloads actionlint binary). Run once.
scripts/setup-dev.sh

# One-shot lint + format + test (mirrors .github/workflows/ci.yml).
# Each auto-activates .venv/ if scripts/setup-dev.sh has run.
scripts/lint.sh                             # ruff + yamllint + actionlint + markdownlint
scripts/format.sh                           # auto-fix everything fixable, then run lint.sh
scripts/test.sh                             # pytest + coverage report (90% threshold)
# Each script also takes an optional name/pattern to scope, e.g.:
#   scripts/lint.sh ruff
#   scripts/format.sh markdown
#   scripts/test.sh -k strip_section
#   COVERAGE=html scripts/test.sh           # also write htmlcov/
# Required toolchain: python3-venv, curl, npx (for markdownlint-cli2).
# Configs:
#   ruff       → pyproject.toml
#   yamllint   → .yamllint.yml
#   markdown   → .markdownlint.jsonc + .markdownlintignore
#   pytest     → pyproject.toml [tool.pytest.ini_options] / [tool.coverage.*]

# Materialize the two demo branches and push them
scripts/setup-demo-branches.sh           # push
scripts/setup-demo-branches.sh --no-push # local only

# Sample app under sample-app/ (used as the app-under-test in CI)
cd sample-app && npm ci && npm run build && npm run start -- -p 3000
cd sample-app && npm run dev   # hot-reload during local UI tweaks
cd sample-app && npm run lint  # next lint
```

Releasing is a force-tag dance — see the "Releasing" section in [README.md](README.md). Consumers track the floating `v1` tag, so any landed fix on `main` ships by `git tag -fa v1 … && git push origin v1 --force`.

## Architecture: how a single `@qailify` comment flows through

The action.yml is a composite of ~21 sequential steps. The control flow is **`steps.parse.outputs.command`-gated** — every later step has an `if:` that checks the parsed command (`plan` | `edit_plan` | `review` | `invalid` | `none`) plus, for review/edit_plan, `steps.preflight.outputs.skip != 'true'`.

```
issue_comment → parse_command.py ─┬─► invalid  ─► post_invalid.py ─► (stop)
                                   │
                                   ├─► plan     ──────────────────────┐
                                   │                                  │
                                   ├─► edit_plan ─► preflight.py      │
                                   │      ├─ no plan? → no-plan reply │
                                   │      └─ plan exists? ────────────┤
                                   │                                  │
                                   └─► review   ─► preflight.py       │
                                          ├─ no plan? → no-plan reply │
                                          └─ plan exists? ────────────┤
                                                                      ▼
                                                  post_status.py (status comment)
                                                                      ▼
                                                  collect_context.py writes
                                                  /tmp/qailify-context.*
                                                                      ▼
                                                  (review only) checkout PR head,
                                                  setup-node/ruby/beam, start app,
                                                  install playwright, gen MCP cfg
                                                                      ▼
                                                  load prompt → claude-code-action
                                                  (anthropics/claude-code-action@v1)
                                                                      ▼
                                                  finalize.py (always, on success/failure)
                                                                      ▼
                                                  (review only) upload screenshots,
                                                  stop app
```

Claude receives compact context from `collect_context.py` instead of discovering
PR and Linear data itself. It writes `/tmp/qailify-plan.md`,
`/tmp/qailify-plan-updated.md`, or `/tmp/qailify-review-results.json`;
`finalize.py` owns GitHub/Linear posting, plan patching, duplicate cleanup,
footer/cost stamping, review Markdown rendering, and screenshot embedding.

## The HTML-marker comment system

QAIlify finds and updates comments using `<!-- qailify:*:v1 -->` markers in the body. These are load-bearing — touching them breaks everything. The set:

| Marker | Owner | Purpose |
| --- | --- | --- |
| `qailify:plan:v1` | Claude output + finalize.py | Anchors the plan comment. `review` and `edit_plan` find the plan via this marker. **Must be line 1.** |
| `qailify:status:v1` | post_status.py | Status comment for plan / edit_plan ("working on it" → success footer). |
| `qailify:status:done:v1` | finalize.py | Replaces the status comment after edit_plan succeeds. |
| `qailify:review:v1` | post_status.py + finalize.py | Review status comment. **Reused across re-runs** — find_existing_review_comment patches in place to avoid stacking. Stripped before posting to Linear because Linear renders HTML comments visibly; Linear upserts use the visible QAIlify review heading + PR link instead. |
| `qailify:invalid:v1` | post_invalid.py | "Unknown command" reply. Swept on the next valid trigger by every "first response" path (`sweep_stale_response_comments`). |
| `qailify:no-plan:v1` | preflight.py | "No plan found" reply for review/edit_plan. Same sweep semantics as `invalid`. |
| `qailify:error:v1` | finalize.py error_body | Error footer when Claude fails. **Swept on the next trigger** so only the latest error stays — no stacking. |
| `qailify:plan-footer:v1` / `qailify:plan-edits:v1` / `qailify:plan-reviewed:v1` / `qailify:plan-totals:v1` | finalize.py + edit_plan prompt | Four independent footer sections on the plan comment: (1) original `@qailify plan` trigger info, (2) edit history, (3) latest review link, (4) cumulative API cost across every QAIlify run on this PR. Each can be added/refreshed/dropped independently. The plan-totals total is stored even when hidden, and is visible in plan and final comments only when it is positive and not the same as that run's API cost. |

`scripts/common.py` centralizes the helpers:

- **Comment-finding & sweeping**: `find_comment_by_marker`, `sweep_marker_comments`, `sweep_stale_response_comments` (called by post_status / post_invalid / preflight to drop stale invalid/no-plan/error replies on every fresh trigger), `delete_comment_safe`.
- **Footer rendering**: `footer_block(total_usd=...)` for status/Linear comments, `plan_footer_block` for the initial plan footer, `plan_edit_entry` for edit-history bullets, `plan_reviewed_block()` for the Last reviewed link.
- **Plan-comment surgery**: `strip_section(body, marker)` removes one named section while keeping subsequent sections (used to drop stale plan-reviewed without disturbing plan-totals); `strip_from_marker(body, marker)` drops everything from the marker to end (used to rebuild the entire footer region). The four-section footer spec lives in `ALL_SECTION_MARKERS`.
- **Cost tracking**: `cost_usd()` returns this run's API cost as a float; `update_cumulative_cost(plan_id, increment_usd)` bumps the plan-totals section atomically and returns the new total. The plan comment is the single source of truth for cumulative cost — every successful finalize bumps it. Loading comments omit cumulative cost, and final comments show it only when it is positive and not redundant with the run API cost.
- **Linear mention conversion**: `linearize_github_mentions()` swaps known GitHub
  `@username` strings for Linear profile URLs only on Linear-bound comments.
  Unknown users remain as GitHub mentions.

Use these helpers — don't reinvent the gh-api JSON wiring inline.

The plan footer is split into four markered sections specifically because `edit_plan` rewrites the plan body but must preserve the original `Triggered by …` line, the edit-history list, and the cumulative cost. `action.yml` snapshots the pre-edit body to `/tmp/qailify-plan-pre-edit.md` before invoking Claude so finalize.py can rebuild the footer correctly. After `@qailify edit_plan` rewrites the plan body, finalize.py drops the now-stale plan-reviewed section (the plan changed → the prior review no longer applies) but keeps plan-totals.

## Prompts are part of the API

The three files in [prompts/](prompts/) (`plan.md`, `edit-plan.md`, `review.md`) are the actual instructions sent to Claude. They are read inline in the `load-prompt` step (workspace-relative `@path` references in claude-code-action don't resolve from `$GITHUB_ACTION_PATH`, so the contents are heredoc'd into a step output).

Treat these as production code:

- The `<!-- qailify:plan:v1 -->` line-1 requirement, the `## 🧪` headings,
  `/tmp/qailify-review-results.json` schema, and the `📸 step-N.png` placeholder
  format are consumed by finalize.py and `upload_screenshots.embed()`. Don't
  change one side without the other.
- The `📸 step-N.png` token is what `embed()` substitutes into a Markdown image tag once screenshots are uploaded.
- `prompts/edit-plan.md` explicitly tells Claude to strip everything from `<!-- qailify:plan-footer:v1 -->` onwards, because finalize.py owns that region.

## Effort and Linear are cross-cutting concerns

Three knobs flow end-to-end and need to stay in sync wherever they're consumed:

- **`effort`** (`low` | `normal` | `high`): plan step cap (3/6/10), Claude `--max-turns`, review retries, sleep duration, cross-browser/mobile coverage. Defined in `action.yml`, validated in `parse_command.py`, consumed in all three prompt files. If you add a new effort-sensitive behavior, update both action.yml's `--max-turns` ternary AND the corresponding prompt's effort table.
- **`LINEAR_API_KEY`**: optional. When unset, `review` inlines the full report on the PR; when set, the report goes on the linked Linear issue and the PR gets a short reference comment. The fallback path matters — `upload_screenshots.py` has both a Linear `fileUpload` primary path and a `qailify-screenshots` git branch fallback that uses GitHub comment-safe relative image links for private repos. When Linear is ready, finalize uploads screenshots to Linear first and only pushes to GitHub if posting the Linear report fails.
- **`app-login-prompt`**: optional. Passed to plan/review prompts as
  `QAILIFY_APP_LOGIN_PROMPT`; review must sign in before executing plan steps
  when it is set. The sample and demo apps use `demo@qailify.dev` /
  `qailify-demo`.
- **`browsers`** + **`check-responsive`**: the first `browsers` entry is the MCP primary and gets the full plan walk; extras get a CLI screenshot pass (or full re-walks at `effort: high`). Mobile re-walk is a separate axis layered on top. The MCP config is generated at runtime in `action.yml` ("Generate MCP config (review)") because Playwright MCP only takes one `--browser` flag.

## Working in this repo

- **Editing prompts**: Re-read the corresponding finalize/upload code path before changing structural elements. The plan footer marker semantics in particular (`plan-footer:v1` / `plan-edits:v1` / `plan-reviewed:v1`) are subtle — see `_append_plan_edit_entry` and `_stamp_review_link_on_plan` in [scripts/finalize.py](scripts/finalize.py).
- **Editing scripts**: All scripts live under [scripts/](scripts/) and import from `common.py`. They run inside the GitHub Actions runner (Python 3 stdlib only — no `requirements.txt`). They use `gh` CLI (already authenticated via `GH_TOKEN`) for GitHub APIs and `curl` for Linear's GraphQL.
- **Editing action.yml**: Every Claude-invoking step (`Run Claude (plan|edit_plan|review)`) has `continue-on-error: true` so that finalize.py's `if: always()` step can convert a Claude failure into a friendly error comment instead of a red CI run with no explanation.
- **The sample app under `sample-app/`** is just a Next.js todo demo — used as the app-under-test in CI and for the demo PRs. It is not infrastructure for QAIlify itself; treat it like any other sample fixture.
- **`demo/clean-feature/` and `demo/buggy-feature/`** contain *replacement* trees for `sample-app/` that `setup-demo-branches.sh` rsyncs onto a fresh branch. They aren't applied to `main`. Editing them only matters for the demo PRs.

## Files Claude generally shouldn't touch

- `.github/workflows/qailify.yml` — this repo's self-dogfooding workflow. Has hardcoded `start-app-cmd` for the sample app; only change if the sample app's boot story changes.
- `assets/`, `LICENSE`, `.gitignore` — static.
- `sample-app/.next/`, `sample-app/node_modules/` — build/install output.
