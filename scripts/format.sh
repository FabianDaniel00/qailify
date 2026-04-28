#!/usr/bin/env bash
# Format every file the linters complain about. Run this before pushing.
#
#   scripts/format.sh          # apply all formatters
#   scripts/format.sh ruff     # only Python formatter
#   scripts/format.sh markdown # only markdown auto-fixes
#
# What this does:
#   - ruff format scripts/             # rewrite Python to canonical layout
#   - ruff check --fix scripts/        # auto-fix safe lint issues (imports, etc.)
#   - markdownlint-cli2 --fix          # auto-fix safe markdown issues
#
# yamllint and actionlint are linters only — no auto-fix. After formatting,
# run scripts/lint.sh to check anything the formatters left behind.

set -euo pipefail
cd "$(dirname "$0")/.."

if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

only="${1:-}"
ran=()
python_targets=(scripts tests)

run() {
  local name="$1"; shift
  if [[ -n "$only" && "$only" != "$name" ]]; then return 0; fi
  ran+=("$name")
  echo "── $name ──"
  "$@"
  echo
}

if command -v ruff >/dev/null 2>&1; then
  run ruff ruff format "${python_targets[@]}"
  run ruff ruff check --fix "${python_targets[@]}"
else
  echo "✗ ruff not found on PATH"
fi

if command -v npx >/dev/null 2>&1; then
  # markdownlint-cli2 returns non-zero when any rule remains unfixable.
  # That's expected here (e.g. MD040 we keep disabled), so don't propagate it.
  run markdown bash -c "
    npx --yes markdownlint-cli2@0.18 --fix --config .markdownlint.jsonc \
      'README.md' 'CLAUDE.md' 'docs/**/*.md' 'prompts/**/*.md' || true
  "
else
  echo "✗ npx not found — markdown auto-fix skipped"
fi

echo "── summary ──"
echo "ran: ${ran[*]:-none}"
echo "next: scripts/lint.sh"
