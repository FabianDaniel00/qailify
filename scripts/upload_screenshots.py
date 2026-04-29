"""Upload QA screenshots. Returns destination-specific URL maps.

Strategy:
  1. Primary: Linear `fileUpload` GraphQL mutation → GCS → public CDN URL.
     Works in Linear and in GitHub.
  2. GitHub PR destination: push to orphan `qailify-screenshots` branch and
     reference screenshots with GitHub relative image links. These render for
     private-repo viewers who have repository access.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

SCREENSHOT_DIR = "/tmp/qailify-screenshots"
ASSETS_BRANCH = "qailify-screenshots"


def _linear_upload_one(png_path: str, linear_api_key: str) -> str | None:
    """Upload one PNG via Linear's fileUpload mutation. Returns asset URL or None."""
    filename = os.path.basename(png_path)
    size = os.path.getsize(png_path)
    q = json.dumps(
        {
            "query": (
                "mutation{"
                f'fileUpload(contentType:"image/png",filename:"{filename}",size:{size})'
                "{uploadFile{uploadUrl assetUrl headers{key value}}}"
                "}"
            )
        }
    )
    try:
        mr = subprocess.run(
            [
                "curl",
                "-sf",
                "-X",
                "POST",
                "https://api.linear.app/graphql",
                "-H",
                f"Authorization: {linear_api_key}",
                "-H",
                "Content-Type: application/json",
                "--data",
                q,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        info = (json.loads(mr.stdout).get("data") or {}).get("fileUpload", {}).get(
            "uploadFile"
        ) or {}
        upload_url, asset_url = info.get("uploadUrl"), info.get("assetUrl")
        if not (upload_url and asset_url):
            return None

        # GCS pre-signed URL was signed with Content-Type: image/png. Always send it;
        # skip any content-type entry from `headers` to avoid duplicates.
        header_args = ["-H", "Content-Type: image/png"]
        for h in info.get("headers") or []:
            if h.get("key", "").lower() != "content-type":
                header_args += ["-H", f"{h['key']}: {h['value']}"]

        ur = subprocess.run(
            ["curl", "-s", "-X", "PUT", *header_args, "--upload-file", png_path, upload_url],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if ur.returncode == 0 and not ur.stdout.strip():
            return asset_url
        if "<Error>" in ur.stdout:
            print(f"GCS PUT {filename} error: {ur.stdout[:300]}", file=sys.stderr)
    except Exception as e:
        print(f"Linear upload error {filename}: {e}\n{traceback.format_exc()}", file=sys.stderr)
    return None


def _git_branch_upload(
    png_paths: list[str], git_token: str, repo: str, pr_number: str, run_id: str
) -> dict[str, str]:
    """Push screenshots to the qailify-screenshots branch for PR comments."""
    urls: dict[str, str] = {}
    assets_dir = tempfile.mkdtemp(prefix="qailify-assets-")
    remote = f"https://x-access-token:{git_token}@github.com/{repo}.git"
    try:
        clone = subprocess.run(
            [
                "git",
                "clone",
                "--depth=1",
                "--branch",
                ASSETS_BRANCH,
                "--single-branch",
                remote,
                assets_dir,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if clone.returncode != 0:
            shutil.rmtree(assets_dir, ignore_errors=True)
            os.makedirs(assets_dir)
            subprocess.run(
                ["git", "init", "-b", ASSETS_BRANCH, assets_dir], check=True, capture_output=True
            )
            subprocess.run(
                ["git", "-C", assets_dir, "remote", "add", "origin", remote],
                check=True,
                capture_output=True,
            )

        subprocess.run(
            ["git", "-C", assets_dir, "config", "user.name", "qailify-bot"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "git",
                "-C",
                assets_dir,
                "config",
                "user.email",
                "qailify-bot@users.noreply.github.com",
            ],
            check=True,
            capture_output=True,
        )

        rel = f"pr-{pr_number}/run-{run_id}"
        target = os.path.join(assets_dir, rel)
        os.makedirs(target, exist_ok=True)
        for p in png_paths:
            shutil.copy2(p, os.path.join(target, os.path.basename(p)))

        subprocess.run(["git", "-C", assets_dir, "add", "."], check=True, capture_output=True)
        subprocess.run(
            [
                "git",
                "-C",
                assets_dir,
                "commit",
                "-m",
                f"qailify: screenshots for PR #{pr_number} run {run_id}",
            ],
            capture_output=True,
            text=True,
        )
        push = subprocess.run(
            ["git", "-C", assets_dir, "push", "-u", "origin", ASSETS_BRANCH],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if push.returncode == 0:
            for p in png_paths:
                fn = os.path.basename(p)
                urls[fn] = f"../blob/{ASSETS_BRANCH}/{rel}/{fn}?raw=true"
        else:
            print(f"git push failed: {push.stderr[:400]}", file=sys.stderr)
    except Exception as e:
        print(f"git-push error: {e}\n{traceback.format_exc()}", file=sys.stderr)
    finally:
        shutil.rmtree(assets_dir, ignore_errors=True)
    return urls


def upload_all(
    repo: str, pr_number: str, run_id: str, linear_api_key: str, git_token: str
) -> dict[str, dict[str, str]]:
    """Upload every PNG in SCREENSHOT_DIR.

    Returns {"linear": {filename: cdn_url}, "github": {filename: relative_url}}.
    """
    urls: dict[str, dict[str, str]] = {"linear": {}, "github": {}}
    paths = sorted(glob.glob(f"{SCREENSHOT_DIR}/step-*.png"))
    if not paths:
        return urls

    if linear_api_key:
        for p in paths:
            if u := _linear_upload_one(p, linear_api_key):
                urls["linear"][os.path.basename(p)] = u

    if git_token:
        urls["github"] = _git_branch_upload(paths, git_token, repo, pr_number, run_id)
    return urls


def embed(text: str, urls: dict[str, str]) -> str:
    """Replace `📸 step-N.png` markers with markdown image tags."""
    for filename, url in urls.items():
        step = filename.replace(".png", "")
        text = text.replace(f"`📸 {filename}`", f"![{step}]({url})")
        text = text.replace(f"📸 {filename}", f"![{step}]({url})")
    return text
