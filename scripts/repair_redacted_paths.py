#!/usr/bin/env python3
"""Repair GitHub paths that SWE-chat's anonymization cut in a built task's recorded files.

The dataset turned `github.com/entireio/cli/cmd/entire/cli/strategy` into `github.comstrategy`, so the repo no longer
compiles and `mise install` fails. Each cut path is restored only when exactly one full path in the repo's HEAD commit
(or in the file's own HEAD version) ends in the same text; anything ambiguous is left alone and listed.

    python scripts/repair_redacted_paths.py SLUG [SLUG ...] [--apply]
"""
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FULL = re.compile(r"github\.com/[\w./-]*[\w-]")
CUT = re.compile(r"github\.com([A-Za-z_][\w-]*)")


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, errors="replace").stdout


def main():
    apply = "--apply" in sys.argv
    for slug in [a for a in sys.argv[1:] if not a.startswith("--")]:
        repo = ROOT / "tasks" / slug / "environment/repo"
        index = defaultdict(set)
        for line in git(repo, "grep", "-hoE", r"github\.com/[A-Za-z0-9_./-]*[A-Za-z0-9_-]", "HEAD").splitlines():
            index[line.rsplit("/", 1)[1]].add(line)
        fixed, left = 0, defaultdict(set)
        for st in git(repo, "status", "--porcelain", "-uall").splitlines():
            rel = st[3:].strip('"')
            f = repo / rel
            if not f.is_file() or f.is_symlink():
                continue
            try:
                txt = f.read_bytes().decode()
            except UnicodeDecodeError:
                continue
            own = defaultdict(set)
            for m in FULL.findall(git(repo, "show", f"HEAD:{rel}")):
                own[m.rsplit("/", 1)[1]].add(m)

            def sub(m):
                nonlocal fixed
                for idx in (own, index):
                    if len(idx[m.group(1)]) == 1:
                        fixed += 1
                        return next(iter(idx[m.group(1)]))
                left[m.group(1)].add(rel)
                return m.group(0)
            new = CUT.sub(sub, txt)
            if apply and new != txt:
                f.write_bytes(new.encode())
        print(f"{slug}: {fixed} paths {'restored' if apply else 'restorable'}; left alone: "
              f"{ {k: (sorted(v)[:3], sorted(index[k])[:4]) for k, v in left.items()} }")


if __name__ == "__main__":
    main()
