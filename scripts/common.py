"""Shared helpers for QAIlify scripts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time


def repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def run_id() -> str:
    return os.environ.get("GITHUB_RUN_ID", "")


def run_url() -> str:
    return f"https://github.com/{repo()}/actions/runs/{run_id()}"


def elapsed_str() -> str:
    raw = os.environ.get("QAILIFY_START_TIME", "")
    if not raw:
        return ""
    elapsed = int(time.time()) - int(raw)
    return f"{elapsed // 60}m {elapsed % 60}s" if elapsed >= 60 else f"{elapsed}s"


def cost_str() -> str:
    runner_temp = os.environ.get("RUNNER_TEMP", "/home/runner/work/_temp")
    path = os.path.join(runner_temp, "claude-execution-output.json")
    print(f"Cost file: {path} (exists: {os.path.exists(path)})")
    if not os.path.exists(path):
        return ""
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as e:
        print(f"cost-file read failed: {e}", file=sys.stderr)
        return ""
    print(f"Cost data ({type(data).__name__}): {str(data)[:200]}")
    cost = 0.0
    if isinstance(data, list):
        cost = sum(i.get("cost_usd", 0) for i in data if isinstance(i, dict))
        if not cost:
            for i in reversed(data):
                if isinstance(i, dict) and i.get("total_cost_usd"):
                    cost = i["total_cost_usd"]
                    break
    elif isinstance(data, dict):
        cost = data.get("total_cost_usd") or data.get("cost_usd") or 0
    out = f"${cost:.4f}" if cost else ""
    if out:
        print(f"Cost: {out}")
    return out


def footer_block() -> str:
    parts = []
    if e := elapsed_str():
        parts.append(f"Generated in {e}")
    if c := cost_str():
        parts.append(f"API cost: {c}")
    return ("\n\n---\n_" + " · ".join(parts) + "_") if parts else ""


def _gh_input_json(body: str) -> str:
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump({"body": body}, f)
        return f.name


def patch_comment(comment_id: str, body: str) -> None:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        ["gh", "api", "-X", "PATCH",
         f"repos/{repo()}/issues/comments/{comment_id}", "--input", tmp],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()


def post_comment(pr_number: str, body: str) -> str:
    tmp = _gh_input_json(body)
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/{pr_number}/comments",
         "--input", tmp, "--jq", ".id"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(r.stderr or r.stdout, file=sys.stderr)
        r.check_returncode()
    return r.stdout.strip()


def get_comment_body(comment_id: str) -> str:
    r = subprocess.run(
        ["gh", "api", f"repos/{repo()}/issues/comments/{comment_id}"],
        capture_output=True, text=True, check=True,
    )
    return json.loads(r.stdout).get("body", "")


def write_github_env(**pairs: str) -> None:
    path = os.environ["GITHUB_ENV"]
    with open(path, "a") as f:
        for k, v in pairs.items():
            f.write(f"{k}={v}\n")


def write_github_output(**pairs: str) -> None:
    path = os.environ["GITHUB_OUTPUT"]
    with open(path, "a") as f:
        for k, v in pairs.items():
            if "\n" in v:
                f.write(f"{k}<<QAILIFY_EOF\n{v}\nQAILIFY_EOF\n")
            else:
                f.write(f"{k}={v}\n")
