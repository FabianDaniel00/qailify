# Setup

## 1. Add the workflow

In the repo you want QA coverage on, add `.github/workflows/qailify.yml`:

```yaml
name: QAIlify
on:
  issue_comment:
    types: [created]

jobs:
  qailify:
    if: github.event.issue.pull_request != null && startsWith(github.event.comment.body, '@qailify')
    runs-on: ubuntu-latest
    permissions:
      contents: write        # needed for the qailify-screenshots asset branch
      pull-requests: write
      issues: write
    steps:
      - uses: actions/checkout@v4
      - uses: FabianDaniel00/qailify@v1
        with:
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
          linear-api-key:    ${{ secrets.LINEAR_API_KEY }}
          start-app-cmd:     ${{ secrets.START_APP_CMD }}
          app-url:           http://localhost:3000
          app-login-prompt:  "Sign in with the QA test user before reviewing."
```

## Action inputs — full reference

| Input              | Required | Default                 | What it does                                                                                                                                                                                |
| ------------------ | :------: | ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `anthropic-api-key` |   ✅     | —                       | Anthropic API key. Drives the Claude model.                                                                                                                                                 |
| `linear-api-key`   |          | `""`                    | Linear personal API key. Without it, the full QA report lands inline on the PR instead of the linked Linear ticket.                                                                          |
| `start-app-cmd`    |          | `""`                    | Shell command that boots the app under test before `@qailify review`. Runs in the PR root. Example: `cd sample-app && npm ci && npm run build && npm run start -- -p 3000`. Plan/edit_plan don't need it. |
| `app-url`          |          | `http://localhost:3000` | URL that must become reachable before the review starts. Point it at `localhost` after `start-app-cmd` binds a port, or at a preview-deployment URL if you leave `start-app-cmd` empty.       |
| `app-login-prompt` |          | `""`                    | Optional login instructions for `@qailify review`. Include the test username/password and steps to sign in. Empty means no login is required. |
| `stack`            |          | `node`                  | Runtime family to install for the app under test (review only). One of `node`, `rails`, `phoenix`, `other`. Node is always installed regardless — Playwright MCP needs it. Pin versions via the `*-version` inputs. See "Stacks beyond the defaults" below. |
| `node-version`     |          | `20`                    | Node version installed by `setup-node` (always). Accepts anything `setup-node` does — `lts/*`, `20.x`, `20.11.0`, etc. |
| `ruby-version`     |          | `3.3`                   | Ruby version installed by `setup-ruby` when `stack: rails`. Ignored otherwise. |
| `erlang-version`   |          | `26`                    | Erlang/OTP version installed by `setup-beam` when `stack: phoenix`. Ignored otherwise. |
| `elixir-version`   |          | `1.17`                  | Elixir version installed by `setup-beam` when `stack: phoenix`. Ignored otherwise. |
| `browsers`         |          | `chromium`              | Comma-separated list of Playwright browsers to exercise. Valid values: `chromium`, `firefox`, `webkit`. The first entry is the MCP primary (full plan runs there); extras get a cross-browser visual check. |
| `check-responsive` |          | `false`                 | When `true`, the review also walks key plan steps at 375×667 mobile viewport and flags layout regressions.                                                                                    |
| `effort`           |          | `normal`                | Thoroughness dial: `low` · `normal` · `high`. Drives plan breadth, review depth, turn budget, run-time, and API cost together. `high` re-walks every step in every extra browser and at mobile viewport (when `check-responsive` is on); `low` does minimum spot checks and skips cross-browser / mobile beyond the single highest-risk step. |
| `model`            |          | `claude-sonnet-4-6`     | Claude model ID. QAIlify was tuned on Sonnet 4.6 with extended thinking.                                                                                                                     |
| `app-id`           |          | `""`                    | Optional numeric GitHub App ID. When set with `app-private-key`, comments post under that App's identity; otherwise they post as `github-actions[bot]`. See §4. |
| `app-private-key`  |          | `""`                    | Optional `.pem` contents of the GitHub App private key.                                                                                                                                      |

### Stacks beyond the defaults

The `stack` input controls which app-runtime gets installed before
`start-app-cmd` runs. Out of the box:

| `stack` value | Installed runtimes                              | Version inputs                                      |
| ------------- | ----------------------------------------------- | --------------------------------------------------- |
| `node`        | Node (default)                                  | `node-version`                                      |
| `rails`       | Node + Ruby                                     | `node-version`, `ruby-version`                      |
| `phoenix`     | Node + Erlang/OTP + Elixir                      | `node-version`, `erlang-version`, `elixir-version`  |
| `other`       | Node only                                       | `node-version`                                      |

Node is always installed because Playwright MCP needs it, regardless of what
the app under test is written in. Pin versions explicitly when reproducibility
matters:

```yaml
- uses: FabianDaniel00/qailify@v1
  with:
    stack:           phoenix
    erlang-version:  "27.0"
    elixir-version:  "1.17.2"
    start-app-cmd:   "cd sample-app && mix deps.get && mix phx.server"
```

If your app uses something else (Go, Django, Java, .NET, …), set
`stack: other` and add your own setup step **before** the QAIlify action:

```yaml
steps:
  - uses: actions/checkout@v4
  - uses: actions/setup-go@v5      # or setup-python, setup-java, etc.
    with:
      go-version: "1.22"
  - uses: FabianDaniel00/qailify@v1
    with:
      stack: other
      start-app-cmd: "go run ./cmd/server"
      app-url: http://localhost:3000
      ...
```

`start-app-cmd` runs in the PR root, so anything reachable in `$PATH` after
your setup step will work.

## 2. Add secrets

In **Settings → Secrets and variables → Actions**:

| Secret              | Required | Where to get it                                                                        |
| ------------------- | :------: | -------------------------------------------------------------------------------------- |
| `ANTHROPIC_API_KEY` |    ✅    | <https://console.anthropic.com/> → API keys                                            |
| `LINEAR_API_KEY`    |          | Linear → Settings → Account → Security & Access → **Personal API keys**                |
| `START_APP_CMD`     |          | Shell command that boots your app, e.g. `npm ci && npm run build && npm start -- -p 3000`. Can also be passed inline on the action if not sensitive. |

Without `LINEAR_API_KEY`, the full QA report lands inline on the PR instead of
the linked Linear ticket. Without either `START_APP_CMD` or a reachable
preview URL in `app-url`, `@qailify review` will fail — plan/edit_plan still
work.

## 3. Linear integration (optional)

Install the Linear GitHub integration from
<https://linear.app/settings/integrations/github>. Once connected, Linear
auto-comments each PR with its linked issue URL whenever the PR title, branch
name, or description contains an issue ID (e.g. `ABC-123`).

The bot detects Linear tickets by checking the PR's Linear attachment via the
Linear API and by scanning PR body + comments for
`linear.app/<workspace>/issue/<ID>` URLs. Any mechanism that surfaces the URL
will work too (manual paste, Linear auto-comment, description line).

## 4. Branded comments (optional)

By default, QAIlify comments post as `github-actions[bot]`. To post as your own
GitHub App (custom name + avatar), create an App named **QAIlify** so GitHub
derives the App slug / bot login as `qailify` / `qailify[bot]`:

1. **GitHub → Settings → Developer settings → GitHub Apps → New GitHub App**
2. **Permissions** (repository):
   - Issues: Read & write
   - Pull requests: Read & write
   - Contents: Read & write (for the screenshot asset branch fallback)
   - Actions: Read-only
3. **Webhook**: uncheck _Active_.
4. Upload `assets/qailify-logo.png` (or your own) as the App logo.
5. Create the App, note the **App ID**, generate a private key (`.pem`).
6. Install the App on the repo.
7. Add secrets:
   - `QAILIFY_APP_ID` — numeric App ID
   - `QAILIFY_APP_PRIVATE_KEY` — full `.pem` contents
8. Pass them to the action:
   ```yaml
   - uses: FabianDaniel00/qailify@v1
     with:
       …
       app-id:          ${{ secrets.QAILIFY_APP_ID }}
       app-private-key: ${{ secrets.QAILIFY_APP_PRIVATE_KEY }}
   ```

QAIlify can be triggered with either `@qailify` or `@qailify[bot]` when your App
uses that slug. Installing the App on the repository or organization gives the
App access, and the App name/slug is the best-effort path for GitHub's `@`
mention UI. GitHub controls whether installed App bot accounts appear in the
autocomplete menu, so repository code cannot force QAIlify to be listed when a
user types `@`. If GitHub does not list it, users can still type `@qailify`
manually.

Installing the App alone is not enough for a composite action to post as that
App: the workflow still needs `app-id` and `app-private-key` so
`actions/create-github-app-token` can mint an installation token inside the
runner. If those credentials are missing, invalid, or the App is not installed
on the repository, QAIlify falls back to `github-actions[bot]`.

An install-only branded flow would require a hosted QAIlify service or token
broker that owns the App private key outside the consuming repository.

## 5. Verify

On a PR in the consuming repo, comment `@qailify plan`. Within ~30s:

- A check run appears named **QAIlify / qailify**.
- A PR comment is posted whose first line is `<!-- qailify:plan:v1 -->`.

If it fails, open the job logs. Common issues:

- **Missing `ANTHROPIC_API_KEY`** — action fails before Claude starts.
- **`@qailify` not detected** — with the workflow guard above, the comment must
  start with `@qailify`; a reply-quote line or leading whitespace prevents the
  job from starting.
- **Review times out starting the app** — check `START_APP_CMD` and the `app log`
  tail printed at the end of the run. Default wait timeout is 5 minutes.
