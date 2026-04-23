# Setup

You need four things wired up before `@qailify` can do anything:

1. The **QAIlify GitHub App** created and installed (so comments show as "QAIlify",
   not "claude bot").
2. Two **repo secrets**: `ANTHROPIC_API_KEY` and `LINEAR_API_KEY`.
3. A **Linear ↔ GitHub integration** so the ticket gets auto-linked on the PR.
4. The **logo** committed to `assets/qailify-logo.svg` (already in this repo) so the
   inline `<img>` in comments resolves.

## 1. Create the QAIlify GitHub App

The commenter identity shown on PR/issue comments is tied to whichever GitHub App
is installed and whose token the workflow uses. By default, `claude-code-action`
uses the **Claude** app and comments show as _claude (Bot)_. To show **QAIlify**
instead, create your own GitHub App.

### 1a. Create the App

1. Go to **GitHub → Settings → Developer settings → GitHub Apps → New GitHub App**.
2. Set:
   - **App name**: `QAIlify` (must be unique across GitHub)
   - **Homepage URL**: your repo URL
   - **Webhook**: uncheck _Active_ (not needed)
   - **Permissions**:
     - Repository: _Issues_ → Read & write
     - Repository: _Pull requests_ → Read & write
     - Repository: _Contents_ → Read-only
     - Repository: _Actions_ → Read-only
3. Upload `assets/qailify-logo.svg` as the App's **logo** (square image, GitHub
   accepts SVG).
4. Click **Create GitHub App**.
5. Note the **App ID** shown on the app settings page.
6. Scroll to **Private keys** → **Generate a private key**. Save the `.pem` file.

### 1b. Install the App on your repo

On the App settings page → **Install App** → select your repo.

### 1c. Add the App secrets

In **Settings → Secrets and variables → Actions**, add:

| Secret                    | Value                                                      |
| ------------------------- | ---------------------------------------------------------- |
| `QAILIFY_APP_ID`          | The numeric App ID from step 5                             |
| `QAILIFY_APP_PRIVATE_KEY` | Full contents of the `.pem` file (multi-line secret is OK) |

That's it. The workflow already contains a `Generate QAIlify app token` step in
every job that automatically activates when these two secrets are present. When they
are, every comment — the instant "working on it" message, the plan, the review
summary, and any error message — will be posted under the **QAIlify** identity with
the logo you uploaded as the App's avatar.

### Fallback (no custom App)

If you skip this step, the workflow still works fine. The instant status comment and
the error comment are posted using `GITHUB_TOKEN` (shows as _github-actions Bot_),
and the Claude action comments appear as _claude Bot_. The QAIlify branding inside
the comment body is still present in all cases.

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
