"""Tests for scripts/upload_screenshots.py — Linear upload, git fallback, embed."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys

import pytest


@pytest.fixture
def us(env):
    if "upload_screenshots" in sys.modules:
        return importlib.reload(sys.modules["upload_screenshots"])
    import upload_screenshots  # noqa: F401

    return sys.modules["upload_screenshots"]


# ---- embed -------------------------------------------------------------


def test_embed_replaces_token(us):
    text = "Step 1.1 — pass 📸 step-1.png"
    out = us.embed(text, {"step-1.png": "https://cdn/step-1.png"})
    assert out == "Step 1.1 — pass ![step-1](https://cdn/step-1.png)"


def test_embed_replaces_backticked_token(us):
    text = "Step 1.1 `📸 step-1.png`"
    out = us.embed(text, {"step-1.png": "https://cdn/x"})
    assert out == "Step 1.1 ![step-1](https://cdn/x)"


def test_embed_multiple(us):
    text = "📸 step-1.png and 📸 step-2.png"
    out = us.embed(
        text,
        {
            "step-1.png": "https://a",
            "step-2.png": "https://b",
        },
    )
    assert "![step-1](https://a)" in out
    assert "![step-2](https://b)" in out


def test_embed_unknown_token_kept(us):
    text = "📸 step-99.png"
    out = us.embed(text, {})
    assert out == text


# ---- _linear_upload_one ------------------------------------------------


class _FakeRun:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def _make_png(path):
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * 10)
    return path


def test_linear_upload_one_success(us, tmp_path, monkeypatch):
    png = _make_png(tmp_path / "step-1.png")
    seq = iter(
        [
            # fileUpload mutation
            _FakeRun(
                stdout=json.dumps(
                    {
                        "data": {
                            "fileUpload": {
                                "uploadFile": {
                                    "uploadUrl": "https://gcs.put",
                                    "assetUrl": "https://cdn.asset",
                                    "headers": [{"key": "X-Goog-Token", "value": "tk"}],
                                }
                            }
                        }
                    }
                )
            ),
            # GCS PUT (empty stdout = success)
            _FakeRun(stdout=""),
        ]
    )
    monkeypatch.setattr(us.subprocess, "run", lambda cmd, **kw: next(seq))
    assert us._linear_upload_one(str(png), "key") == "https://cdn.asset"


def test_linear_upload_one_no_upload_url(us, tmp_path, monkeypatch):
    png = _make_png(tmp_path / "step-1.png")
    monkeypatch.setattr(
        us.subprocess,
        "run",
        lambda cmd, **kw: _FakeRun(
            stdout=json.dumps({"data": {"fileUpload": {"uploadFile": None}}})
        ),
    )
    assert us._linear_upload_one(str(png), "key") is None


def test_linear_upload_one_gcs_error(us, tmp_path, monkeypatch, capsys):
    png = _make_png(tmp_path / "step-1.png")
    seq = iter(
        [
            _FakeRun(
                stdout=json.dumps(
                    {
                        "data": {
                            "fileUpload": {
                                "uploadFile": {
                                    "uploadUrl": "https://gcs.put",
                                    "assetUrl": "https://cdn",
                                }
                            }
                        }
                    }
                )
            ),
            _FakeRun(stdout="<Error>denied</Error>"),
        ]
    )
    monkeypatch.setattr(us.subprocess, "run", lambda cmd, **kw: next(seq))
    assert us._linear_upload_one(str(png), "key") is None
    assert "GCS PUT" in capsys.readouterr().err


def test_linear_upload_one_handles_exception(us, tmp_path, monkeypatch, capsys):
    png = _make_png(tmp_path / "step-1.png")

    def boom(cmd, **kw):
        raise OSError("network down")

    monkeypatch.setattr(us.subprocess, "run", boom)
    assert us._linear_upload_one(str(png), "key") is None
    assert "Linear upload error" in capsys.readouterr().err


def test_linear_upload_one_handles_timeout(us, tmp_path, monkeypatch):
    """TimeoutExpired is an Exception subclass → caught, returns None."""
    png = _make_png(tmp_path / "step-1.png")

    def timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 30)

    monkeypatch.setattr(us.subprocess, "run", timeout)
    assert us._linear_upload_one(str(png), "key") is None


# ---- _git_branch_upload ------------------------------------------------


def test_git_branch_upload_returns_relative_comment_links(us, tmp_path, monkeypatch):
    png = _make_png(tmp_path / "step-1.png")
    monkeypatch.setattr(us.subprocess, "run", lambda *a, **kw: _FakeRun(stdout=""))
    out = us._git_branch_upload([str(png)], "tk", "owner/repo", "42", "99")
    assert out == {"step-1.png": "../blob/qailify-screenshots/pr-42/run-99/step-1.png?raw=true"}
    assert "raw.githubusercontent.com" not in out["step-1.png"]


# ---- upload_all --------------------------------------------------------


def test_upload_all_no_files(us, tmp_path, monkeypatch):
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(tmp_path))
    assert us.upload_all("repo", "42", "1", "key", "tk") == {"linear": {}, "github": {}}


def test_upload_all_linear_only(us, tmp_path, monkeypatch):
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    _make_png(shot_dir / "step-1.png")
    _make_png(shot_dir / "step-2.png")
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(shot_dir))
    monkeypatch.setattr(us, "_linear_upload_one", lambda p, k: "https://linear/" + p.split("/")[-1])
    monkeypatch.setattr(
        us, "_git_branch_upload", lambda *a, **kw: pytest.fail("git fallback shouldn't run")
    )
    out = us.upload_all("repo", "42", "1", "key", "")
    assert out == {
        "linear": {
            "step-1.png": "https://linear/step-1.png",
            "step-2.png": "https://linear/step-2.png",
        },
        "github": {},
    }


def test_upload_all_tracks_linear_and_github_destinations(us, tmp_path, monkeypatch):
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    _make_png(shot_dir / "step-1.png")
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(shot_dir))
    monkeypatch.setattr(us, "_linear_upload_one", lambda p, k: "https://linear/step-1.png")
    monkeypatch.setattr(
        us,
        "_git_branch_upload",
        lambda paths, t, r, pr, rid: {
            "step-1.png": "../blob/qailify-screenshots/pr-42/run-1/step-1.png?raw=true"
        },
    )
    out = us.upload_all("repo", "42", "1", "key", "tk")
    assert out["linear"] == {"step-1.png": "https://linear/step-1.png"}
    assert out["github"] == {
        "step-1.png": "../blob/qailify-screenshots/pr-42/run-1/step-1.png?raw=true"
    }


def test_upload_all_falls_back_to_git_for_failures(us, tmp_path, monkeypatch):
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    _make_png(shot_dir / "step-1.png")
    _make_png(shot_dir / "step-2.png")
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(shot_dir))
    monkeypatch.setattr(
        us,
        "_linear_upload_one",
        # First succeeds, second returns None.
        lambda p, k: "https://linear/step-1" if "step-1" in p else None,
    )
    monkeypatch.setattr(
        us,
        "_git_branch_upload",
        lambda paths, t, r, pr, rid: {
            "step-1.png": "../blob/qailify-screenshots/pr-42/run-1/step-1.png?raw=true",
            "step-2.png": "../blob/qailify-screenshots/pr-42/run-1/step-2.png?raw=true",
        },
    )
    out = us.upload_all("repo", "42", "1", "key", "tk")
    assert out["linear"]["step-1.png"] == "https://linear/step-1"
    assert "step-2.png" not in out["linear"]
    assert out["github"]["step-2.png"] == (
        "../blob/qailify-screenshots/pr-42/run-1/step-2.png?raw=true"
    )
    assert "raw.githubusercontent.com" not in out["github"]["step-2.png"]


def test_upload_all_no_linear_key_uses_git(us, tmp_path, monkeypatch):
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    _make_png(shot_dir / "step-1.png")
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(shot_dir))

    def fail(*a, **kw):
        pytest.fail("Linear shouldn't be tried without a key")

    monkeypatch.setattr(us, "_linear_upload_one", fail)
    monkeypatch.setattr(
        us,
        "_git_branch_upload",
        lambda paths, t, r, pr, rid: {
            "step-1.png": "../blob/qailify-screenshots/pr-42/run-1/step-1.png?raw=true"
        },
    )
    out = us.upload_all("repo", "42", "1", "", "tk")
    assert out == {
        "linear": {},
        "github": {"step-1.png": "../blob/qailify-screenshots/pr-42/run-1/step-1.png?raw=true"},
    }


def test_upload_all_no_token_skips_git(us, tmp_path, monkeypatch):
    shot_dir = tmp_path / "shots"
    shot_dir.mkdir()
    _make_png(shot_dir / "step-1.png")
    monkeypatch.setattr(us, "SCREENSHOT_DIR", str(shot_dir))
    monkeypatch.setattr(us, "_linear_upload_one", lambda p, k: None)

    def fail(*a, **kw):
        pytest.fail("git fallback shouldn't run without a token")

    monkeypatch.setattr(us, "_git_branch_upload", fail)
    assert us.upload_all("repo", "42", "1", "key", "") == {"linear": {}, "github": {}}
