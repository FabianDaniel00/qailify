"""Shared fixtures for QAIlify tests.

Tests import the script modules directly, so we add `scripts/` to sys.path
and reset module-level caches (the cost-read cache in common.py) between
tests so cross-test state doesn't leak.

Every test gets a clean GitHub Actions environment by default — the
`env` fixture sets the canonical vars and clears anything the production
helpers consult, so tests opt into trigger/commenter/cost state explicitly.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Reset common.py's cost cache so each test reads fresh."""
    yield
    if "common" in sys.modules:
        sys.modules["common"]._COST_USD_CACHE = None


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Baseline env: GitHub Actions vars set, QAILIFY_* cleared, RUNNER_TEMP
    pointing at a tmp dir so cost reads are deterministic."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "FabianDaniel00/qailify")
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    for k in (
        "QAILIFY_COMMENTER",
        "QAILIFY_TRIGGER",
        "QAILIFY_START_TIME",
        "QAILIFY_STATUS_COMMENT_ID",
    ):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


@pytest.fixture
def common_module(env):
    """Reload the `common` module under the baseline env so module-level
    constants (none affected today, but defensive) don't carry over."""
    if "common" in sys.modules:
        return importlib.reload(sys.modules["common"])
    import common  # noqa: F401

    return sys.modules["common"]
