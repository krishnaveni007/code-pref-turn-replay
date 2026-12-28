#!/usr/bin/env python3
"""fogodev 019e65c0 t5: the reconstructed tree lacks 16 snapshot files and has partial versions of others, so the repo's
gate fails at `cargo fmt`. Rebuild the working tree as (HEAD at the turn) + the user's own PR #694 commit ff26c6e.

    python scripts/repair_fogodev_tags.py BARE_CLONE_WITH_PR694 TMP_DIR
"""
import glob
import subprocess
import sys
from pathlib import Path

bare, tmp = sys.argv[1], Path(sys.argv[2])
repo = Path(glob.glob("tasks/fogodev__019e65c0__t5__*/environment/repo")[0])
HEAD, WORK = "a0fd384", "ff26c6e"
KEEP = "crates/ars-i18n/src/number/mod.rs"


def git(d, *a, ok=True):
    r = subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True)
    if ok and r.returncode:
        raise SystemExit(f"{a}: {r.stderr[-800:]} {r.stdout[-400:]}")
    return r.stdout


git(bare, "worktree", "add", "--detach", "-f", str(tmp), HEAD)
try:
    git(tmp, "-c", "user.name=x", "-c", "user.email=x@x", "cherry-pick", "-n", WORK, ok=False)
    clash = git(tmp, "diff", "--name-only", "--diff-filter=U").split()
    assert clash == [KEEP], clash
    (tmp / KEEP).write_bytes((repo / KEEP).read_bytes())  # recorded in full by the session
    git(tmp, "add", KEEP)
    keep = (repo / ".claude/settings.json").read_text()  # hooks already stripped
    git(repo, "reset", "-q", "--hard")
    git(repo, "clean", "-fdq")
    for line in git(tmp, "diff", "--cached", "--no-renames", "--name-status", "HEAD").splitlines():
        st, p = line.split("\t")
        if st == "D":
            (repo / p).unlink()
        else:
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            (repo / p).write_bytes((tmp / p).read_bytes())
            if p.endswith(".snap"):
                git(repo, "add", p)
    (repo / ".claude/settings.json").write_text(keep)
finally:
    git(bare, "worktree", "remove", "--force", str(tmp), ok=False)
print(git(repo, "log", "-1", "--format=%h %s"), git(repo, "status", "--short"))
