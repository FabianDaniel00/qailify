#!/usr/bin/env bash
# Run every linter that CI gates on, in one go. Mirrors .github/workflows/lint.yml.
#
#   scripts/lint.sh        # run all
#   scripts/lint.sh ruff   # run a single linter (ruff | yamllint | actionlint | markdown)
#
# Exits non-zero on the first failure, but always lists which linters ran so a
# missing tool is obvious. Tools we shell out to:
#   - ruff             (https://docs.astral.sh/ruff/)         — pip install ruff
#   - yamllint         (https://yamllint.readthedocs.io/)     — pip install yamllint
#   - actionlint       (https://github.com/rhysd/actionlint)  — Go binary
#   - markdownlint-cli2 (https://github.com/DavidAnson/markdownlint-cli2) — npx
#
# Each tool's config lives next to its rules:
#   ruff       → pyproject.toml
#   yamllint   → .yamllint.yml
#   markdown   → .markdownlint.jsonc + .markdownlintignore
#   actionlint → no config (defaults are sensible)

set -euo pipefail
cd "$(dirname "$0")/.."

# Auto-activate the venv created by setup-dev.sh, if present, so ruff /
# yamllint / actionlint resolve from there.
if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

only="${1:-}"
fail=0
ran=()
python_targets=(scripts tests)

run() {
  local name="$1"; shift
  if [[ -n "$only" && "$only" != "$name" ]]; then return 0; fi
  ran+=("$name")
  echo "── $name ──"
  if "$@"; then
    echo "✓ $name"
  else
    echo "✗ $name"
    fail=1
  fi
  echo
}

require() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "✗ $1 not found on PATH — install it (see scripts/lint.sh header)"
    fail=1
    return 1
  fi
}

# ruff: lint + format check.
if require ruff; then
  run ruff ruff check "${python_targets[@]}"
  run ruff-format ruff format --check "${python_targets[@]}"
fi

# yamllint: project-wide style check.
if require yamllint; then
  run yamllint yamllint -c .yamllint.yml .
fi

# actionlint: composite action + workflow validation.
# `-shellcheck=` disables the optional shellcheck pass (which trips on our heredocs).
if require actionlint; then
  run actionlint actionlint -shellcheck=
fi

# markdownlint-cli2: prose style. Sourced via npx so we don't require a local install.
if command -v npx >/dev/null 2>&1; then
  run markdown npx --yes markdownlint-cli2@0.18 --config .markdownlint.jsonc \
    'README.md' 'CLAUDE.md' 'docs/**/*.md' 'prompts/**/*.md'
else
  echo "✗ npx not found — markdown lint skipped"
  fail=1
fi

echo "── summary ──"
echo "ran: ${ran[*]:-none}"
exit "$fail"
