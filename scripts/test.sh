#!/usr/bin/env bash
# Run the test suite locally with coverage and the same 90% gate CI enforces.
#
#   scripts/test.sh                  # run all tests, print coverage summary
#   scripts/test.sh -k pattern       # forward args to pytest (e.g. -k strip_section)
#   COVERAGE=html scripts/test.sh    # also write htmlcov/ for browseable coverage

set -euo pipefail
cd "$(dirname "$0")/.."

# Auto-activate the venv created by setup-dev.sh, if present.
if [ -z "${VIRTUAL_ENV:-}" ] && [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

if ! command -v pytest >/dev/null 2>&1; then
  echo "pytest not on PATH — run scripts/setup-dev.sh first" >&2
  exit 1
fi

cov_args=(--cov=scripts --cov-report=term-missing --cov-fail-under="${COVERAGE_FAIL_UNDER:-90}")
if [ "${COVERAGE:-}" = "html" ]; then
  cov_args+=(--cov-report=html)
fi

exec pytest "${cov_args[@]}" "$@"
