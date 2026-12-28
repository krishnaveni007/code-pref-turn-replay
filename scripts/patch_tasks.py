#!/usr/bin/env python3
"""Apply the replay-sandbox fixes to ALREADY BUILT tasks without rebuilding them (no materialize, no model).

  1. proxy remote + origin/* refs (the default-branch bug: refs were never written when branch == default)
  2. replay/broker.py and bin/client from the current sources (gh number matching, --json/--jq projection, canned
     `gh api rate_limit|user`, canned `ssh -T git@github.com`)
  3. Dockerfile + deps/ re-rendered (base image tag with go/bun, `go mod download` layer)

    python scripts/patch_tasks.py            # dry run: prints what would change
    python scripts/patch_tasks.py --apply [--tasks slug1,slug2]

Run `docker build -t turn-replay-eval:cc2.1.273-tc4 docker/` and `docker build -t turn-replay-eval:cc2.1.273-tc5
docker/tc5` afterwards (task images are built on the next run).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tre import tasks  # noqa: E402
from tre.replay import environment as E  # noqa: E402


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--tasks", default="")
    a = ap.parse_args()
    only = set(filter(None, a.tasks.split(",")))
    n = changed_refs = 0
    for d in sorted((ROOT / "tasks").glob("*/")):
        env_dir = d / "environment"
        if not (env_dir / "replay/env.json").exists() or (only and d.name not in only):
            continue
        n += 1
        env = json.loads((env_dir / "replay/env.json").read_text())
        bare, repo = env_dir / "remote.git", env_dir / "repo"
        refs = E.refs_for(env)
        missing = [(b, s) for b, s in refs if not (bare / "refs/heads" / b).exists()]
        changed_refs += bool(missing)
        if not a.apply:
            continue
        for b, s in refs:
            f = bare / "refs/heads" / b
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(s + "\n")
            git(repo, "update-ref", f"refs/remotes/origin/{b}", s)
        if env.get("default_tip"):
            git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{env['default_branch']}")
        b = env["branch"]
        if env.get("pushed_tip") or (b == env["default_branch"] and env.get("default_tip")):
            git(repo, "config", f"branch.{b}.remote", "origin")
            git(repo, "config", f"branch.{b}.merge", f"refs/heads/{b}")
        shutil.copy(E.HERE / "broker.py", env_dir / "replay/broker.py")
        client = (E.HERE / "client.py").read_text().replace("__REPO__", env["repo"]) \
            .replace('"__LOGIN__"', json.dumps(env.get("gh_login") or "user"))
        (env_dir / "bin/client").write_text(client)
        os.chmod(env_dir / "bin/client", 0o755)
        shutil.rmtree(env_dir / "deps", ignore_errors=True)
        _, install = tasks.deps(repo, env_dir / "deps")
        build = json.loads((d / "build.json").read_text())
        (env_dir / "Dockerfile").write_text(tasks.DOCKERFILE.format(base=tasks.BASE_IMAGE, shims=" ".join(build["shims"]),
                                                                  install=install,
                                                                  post=tasks.post_install(repo)))
    print(f"{n} tasks; {changed_refs} had no proxy refs" + ("; patched" if a.apply else " (dry run, use --apply)"))


if __name__ == "__main__":
    main()
