#!/usr/bin/env bash
# Install every dev tool QAIlify needs locally — Python deps in a venv,
# actionlint binary alongside it. Run once, then `scripts/lint.sh` /
# `scripts/format.sh` / `scripts/test.sh` will work.
#
# What gets installed:
#   .venv/                Python 3 venv with: ruff, yamllint, pytest, pytest-cov
#   .venv/bin/actionlint  Pinned actionlint binary
#
# Toolchain prerequisites (we don't try to install these — they're outside Python):
#   - python3 with venv (apt: python3-venv on Debian/Ubuntu/WSL2)
#   - curl
#   - npx (for markdownlint-cli2 — only needed at lint/format time)

set -euo pipefail
cd "$(dirname "$0")/.."

venv=".venv"
actionlint_version="1.7.12"

echo "── 1. Python venv ──"
if [ ! -f "$venv/bin/activate" ]; then
  if [ -d "$venv" ]; then
    echo "Removing broken $venv (directory exists but activate is missing)..."
    rm -rf "$venv"
  fi
  python3 -m venv "$venv"
  echo "Created $venv"
else
  echo "$venv already exists, reusing"
fi

# shellcheck disable=SC1091
source "$venv/bin/activate"
python -m pip install --upgrade pip wheel >/dev/null
python -m pip install -r requirements-dev.txt
echo "Installed: $(python -m pip list --format=freeze | grep -E '^(ruff|yamllint|pytest)' | tr '\n' ' ')"

echo
echo "── 2. actionlint binary ──"
arch=$(uname -m); os=$(uname -s | tr '[:upper:]' '[:lower:]')
case "$arch" in
  x86_64) goarch=amd64 ;;
  aarch64|arm64) goarch=arm64 ;;
  *) echo "Unsupported arch $arch — install actionlint manually"; goarch="" ;;
esac
if [ -n "$goarch" ]; then
  if [ ! -x "$venv/bin/actionlint" ]; then
    url="https://github.com/rhysd/actionlint/releases/download/v$actionlint_version/actionlint_${actionlint_version}_${os}_${goarch}.tar.gz"
    tmp=$(mktemp -d)
    curl -sLf "$url" -o "$tmp/actionlint.tgz"
    tar -xzf "$tmp/actionlint.tgz" -C "$tmp"
    mv "$tmp/actionlint" "$venv/bin/actionlint"
    chmod +x "$venv/bin/actionlint"
    rm -rf "$tmp"
    echo "Installed actionlint $actionlint_version to $venv/bin/actionlint"
  else
    echo "$venv/bin/actionlint already present"
  fi
fi

echo
echo "── 3. markdownlint-cli2 (via npx, no install) ──"
if command -v npx >/dev/null 2>&1; then
  echo "npx available — markdownlint runs via npx --yes at lint time"
else
  echo "⚠ npx not on PATH — install Node so markdown lint can run"
fi

echo
echo "── done ──"
echo "Activate with:    source $venv/bin/activate"
echo "Then run:         scripts/lint.sh · scripts/format.sh · scripts/test.sh"
echo "(The lint/format/test scripts auto-source .venv/bin/activate if they find it.)"
