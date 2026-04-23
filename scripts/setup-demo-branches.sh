#!/usr/bin/env bash
#
# Materialize the two demo PR branches from `demo/clean-feature/` and
# `demo/buggy-feature/` and push them to `origin`. After running this, open a
# PR from each branch into `main` and run `@qailify plan` on it.
#
# Usage:
#   scripts/setup-demo-branches.sh           # create + push both branches
#   scripts/setup-demo-branches.sh --no-push # create locally only
#
set -euo pipefail

PUSH=1
if [[ "${1:-}" == "--no-push" ]]; then PUSH=0; fi

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "refusing to run: working tree has uncommitted changes" >&2
  exit 1
fi

base_branch="$(git symbolic-ref --short HEAD)"
if [[ "$base_branch" != "main" ]]; then
  echo "warning: current branch is '$base_branch', not 'main' — branches will diverge from here" >&2
fi

apply_demo () {
  local name="$1"        # clean-feature | buggy-feature
  local branch="demo/${name}"
  local src="demo/${name}"

  if [[ ! -d "$src" ]]; then
    echo "missing $src" >&2; exit 1
  fi

  echo "=== building $branch ==="
  git switch -C "$branch"

  # Copy every file under $src/sample-app/ into sample-app/, preserving tree.
  # Using rsync so it works for nested paths without us hard-coding them.
  rsync -a --exclude='README.md' "${src}/sample-app/" "sample-app/"

  git add sample-app
  if git diff --cached --quiet; then
    echo "no changes to commit on $branch (did $src/sample-app/ get populated?)" >&2
    exit 1
  fi

  local title
  case "$name" in
    clean-feature) title="feat: add 'Clear completed' button" ;;
    buggy-feature) title="feat: add todo priorities" ;;
    *)             title="demo: $name" ;;
  esac

  git commit -m "$title"

  if [[ $PUSH -eq 1 ]]; then
    git push -u origin "$branch" --force-with-lease
  fi

  git switch "$base_branch"
}

apply_demo clean-feature
apply_demo buggy-feature

echo
echo "Done. Next: open PRs into '$base_branch' from 'demo/clean-feature' and 'demo/buggy-feature',"
echo "link each to a Linear ticket, then comment '@qailify plan' on the PR."
