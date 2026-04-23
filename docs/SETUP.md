# Setup

You need three things wired up before `@qailify` can do anything:

1. The **Claude GitHub App** installed on the repo (so the action can post comments as
   an app-authored identity, not just via `GITHUB_TOKEN`).
2. Two **repo secrets**: `ANTHROPIC_API_KEY` and `LINEAR_API_KEY`.
3. A **Linear ↔ GitHub integration** so the ticket gets auto-linked on the PR.

## 1. Install the Claude GitHub App

Run `/install-github-app` from a Claude Code terminal in the repo, or install it
manually from <https://github.com/apps/claude>. Grant it **read & write** access to
Issues and Pull requests on this repo.

The app is what lets the action authenticate to GitHub when it posts/edits PR
comments. Without it the action will fall back to `GITHUB_TOKEN`, which works for
most things but can run into rate / permission edge cases on fork PRs.

Ref: <https://code.claude.com/docs/en/github-actions>

## 2. Secrets

In **Settings → Secrets and variables → Actions** on the repo, add:

| Secret              | Where to get it                                                         |
| ------------------- | ----------------------------------------------------------------------- |
| `ANTHROPIC_API_KEY` | <https://console.anthropic.com/> → API keys                             |
| `LINEAR_API_KEY`    | Linear → Settings → Account → Security & Access → **Personal API keys** |

> If your org blocks personal API keys, you can swap the Linear MCP server in
> `.github/qailify/mcp-config.json` for one that speaks OAuth (several exist on npm)
> and stash an OAuth token in `LINEAR_API_KEY` instead. The `mcp-config.json` just
> passes the env var through.

## 3. Linear integration

Install the Linear GitHub integration from
<https://linear.app/settings/integrations/github>. Once connected, Linear will
automatically comment on PRs with links to matching issues whenever your PR title,
branch name, or description contains an issue ID (e.g. `ABC-123`).

The bot detects Linear tickets by scanning PR body + comments for
`linear.app/<workspace>/issue/<ID>` URLs, so any mechanism that surfaces that URL in
the PR (manual paste, Linear auto-comment, description line) will work.

## 4. Verify

Open a PR, comment `@qailify plan`. Within ~30s you should see:

- A check run appearing under the PR named **QAIlify / plan**.
- A PR comment authored by the Claude app whose first line is
  `<!-- qailify:plan:v1 -->`.

If the check fails, open the job logs. The most common issues:

- **Missing secret** → action errors out before even starting Claude. Double-check
  secret names (case-sensitive).
- **Linear MCP fails to start** → `mcp-server-linear` couldn't authenticate.
  Test the API key locally: `LINEAR_API_KEY=… npx -y mcp-server-linear`.
- **`@qailify` not detected** → the workflow only responds when the _entire comment_
  starts with `@qailify`. Leading whitespace is OK; a reply-quote line before it is
  not.

## Adapting to your own app

The bundled workflow spins up `sample-app/` on `localhost:3000`. For a real project,
replace that step with either:

- **Local boot**: swap `working-directory`, `npm ci && npm run build && npm run start`
  for whatever starts your app. Make sure it binds to a port and stays up long enough
  for the review step.
- **Preview deployment**: replace the boot step with
  `npx wait-on "$DEPLOY_URL" --timeout 600000`, and set `QAILIFY_TARGET_URL` to
  `$DEPLOY_URL`. Most teams trigger the review job from the
  `deployment_status` event instead of `issue_comment` in that case.
