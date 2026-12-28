#!/usr/bin/env python3
"""Task repos are blobless clones: file contents of older commits are absent, so `git show <old commit>` fails offline.
Downloads the missing objects of the last N commits from the repo's public GitHub page (anonymous, read-only).

  python scripts/backfill_history.py <task slug> ... [--commits 100]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

TASKS = Path(__file__).resolve().parents[1] / "tasks"
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"}


def git(repo, *a, stdin=None, lazy=False):
    env = ENV if lazy else {**ENV, "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.run(["git", "-C", str(repo), "-c", "credential.helper=", *a], input=stdin, capture_output=True, text=True, env=env)


def missing(repo, n: int) -> list[str]:
    out = git(repo, "rev-list", "--objects", "--missing=print", f"-{n}", "HEAD").stdout
    return [x[1:].split()[0] for x in out.splitlines() if x.startswith("?")]


def backfill(slug: str, n: int) -> dict:
    d = TASKS / slug / "environment"
    repo = d / "repo"
    before = missing(repo, n)
    err = ""
    if before:
        r = git(repo, "-c", "url.https://github.com/.insteadOf=git@github.com:", "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags",
                "--no-write-fetch-head", "--recurse-submodules=no", "--refmap=", "--filter=blob:none", "--stdin",
                stdin="\n".join(before) + "\n", lazy=True)
        err = r.stderr.strip()[-160:] if r.returncode else ""
    return {"slug": slug, "missing": len(before), "still_missing": len(missing(repo, n)), **({"error": err} if err else {})}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("slugs", nargs="+")
    ap.add_argument("--commits", type=int, default=100)
    a = ap.parse_args()
    for s in a.slugs:
        print(json.dumps(backfill(s, a.commits)), flush=True)
