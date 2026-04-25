# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

QAIlify is a **reusable GitHub composite action** (no build artifact, no published npm package). Consumers reference it as `FabianDaniel00/qailify@v1` and trigger it by commenting `@qailify <cmd>` on a PR. There is no traditional test suite — validation happens by dogfooding through the workflow at [.github/workflows/qailify.yml](.github/workflows/qailify.yml) on this repo's own PRs (and the two demo branches).

`action.yml` at the repo root **is** the entry point — GitHub resolves `<owner>/<repo>@<tag>` directly to it. There is no compile step.

## Common commands

```bash
# YAML sanity-check the action / workflow before pushing (no project-wide linter)
python3 -c "import yaml; yaml.safe_load(open('action.yml')); print('OK')"
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/qailify.yml')); print('OK')"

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

The action.yml is a composite of ~15 sequential steps. The control flow is **`steps.parse.outputs.command`-gated** — every later step has an `if:` that checks the parsed command (`plan` | `edit_plan` | `review` | `invalid` | `none`) plus, for review/edit_plan, `steps.preflight.outputs.skip != 'true'`.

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

The Claude model **never posts the final user-facing comment directly** for `review` — it writes report files (`/tmp/qailify-linear-report.md`, `/tmp/qailify-review-ref.md`, `/tmp/qailify-linear-issue-uuid.txt`) and `finalize.py` posts them. This split exists because `finalize.py` runs `if: always()` and stamps the trigger/cost/elapsed footer regardless of whether Claude succeeded; it also embeds screenshots after `upload_screenshots.py` returns CDN URLs. For `plan` / `edit_plan`, Claude does PATCH the plan comment itself (per [prompts/plan.md](prompts/plan.md) / [prompts/edit-plan.md](prompts/edit-plan.md)), and finalize only stamps the footer.

## The HTML-marker comment system

QAIlify finds and updates comments using `<!-- qailify:*:v1 -->` markers in the body. These are load-bearing — touching them breaks everything. The set:

| Marker | Owner | Purpose |
| --- | --- | --- |
| `qailify:plan:v1` | Claude (plan/edit_plan) | Anchors the plan comment. `review` and `edit_plan` find the plan via this marker. **Must be line 1.** |
| `qailify:status:v1` | post_status.py | Status comment for plan / edit_plan ("working on it" → success footer). |
| `qailify:status:done:v1` | edit_plan prompt | Replaces the status comment after edit_plan succeeds. |
| `qailify:review:v1` | post_status.py + finalize.py | Review status comment. **Reused across re-runs** — find_existing_review_comment patches in place to avoid stacking. Also used as the marker on Linear-side comments. |
| `qailify:invalid:v1` | post_invalid.py | "Unknown command" reply. Swept by post_status.py on the next valid trigger. |
| `qailify:no-plan:v1` | preflight.py | "No plan found" reply for review/edit_plan. Swept by post_status.py on the next valid trigger. |
| `qailify:error:v1` | finalize.py error_body | Error footer when Claude fails. |
| `qailify:plan-footer:v1` / `qailify:plan-edits:v1` / `qailify:plan-reviewed:v1` | finalize.py + edit_plan prompt | Three independent footer sections on the plan comment so the original `@qailify plan` trigger info, the edit history, and the latest review link can each be added/refreshed/dropped without disturbing the others. |

`scripts/common.py` centralizes the helpers: `find_comment_by_marker`, `sweep_marker_comments`, `delete_comment_safe`, plus `footer_block` / `plan_footer_block` / `plan_edit_entry` / `plan_reviewed_block` for the assorted footer variants. Use these — don't reinvent the gh-api JSON wiring inline.

The plan footer is split into three markered sections specifically because `edit_plan` rewrites the plan body but must preserve the original `Triggered by …` line and the edit-history list. `action.yml` snapshots the pre-edit body to `/tmp/qailify-plan-pre-edit.md` before invoking Claude so finalize.py can rebuild the footer correctly.

## Prompts are part of the API

The three files in [prompts/](prompts/) (`plan.md`, `edit-plan.md`, `review.md`) are the actual instructions sent to Claude. They are read inline in the `load-prompt` step (workspace-relative `@path` references in claude-code-action don't resolve from `$GITHUB_ACTION_PATH`, so the contents are heredoc'd into a step output).

Treat these as production code:

- The `<!-- qailify:plan:v1 -->` line-1 requirement, the `## 🧪` headings, the `📸 step-N.png` placeholder format, the `### 📋 Results` / `### ✅ Acceptance` / `### 📊 Summary` section structure — finalize.py and `upload_screenshots.embed()` all depend on these. Don't change one side without the other.
- The `📸 step-N.png` token is what `embed()` substitutes into a Markdown image tag once screenshots are uploaded.
- `prompts/edit-plan.md` explicitly tells Claude to strip everything from `<!-- qailify:plan-footer:v1 -->` onwards, because finalize.py owns that region.

## Effort and Linear are cross-cutting concerns

Three knobs flow end-to-end and need to stay in sync wherever they're consumed:

- **`effort`** (`low` | `normal` | `high`): plan step cap (3/6/10), Claude `--max-turns`, review retries, sleep duration, cross-browser/mobile coverage. Defined in `action.yml`, validated in `parse_command.py`, consumed in all three prompt files. If you add a new effort-sensitive behavior, update both action.yml's `--max-turns` ternary AND the corresponding prompt's effort table.
- **`LINEAR_API_KEY`**: optional. When unset, `review` inlines the full report on the PR; when set, the report goes on the linked Linear issue and the PR gets a short reference comment. The fallback path matters — `upload_screenshots.py` has both a Linear `fileUpload` primary path and a `qailify-screenshots` git branch fallback, because Linear can't auth-fetch `raw.githubusercontent.com` URLs from private repos.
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
