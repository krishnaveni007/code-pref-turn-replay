#!/usr/bin/env python3
"""Put five shard 1 task repos on the checkout the user really had at the turn (the pool's reconstruction missed it).

    .venv/bin/python scripts/repair_checkouts.py [KEY ...]      # KEY = task prefix; default: all five

Commits come from the public repos and are dated before the turn; nothing newer is fetched. env.json, the proxy
remote, the dependency manifests and the Dockerfile's install line are rebuilt to match. Back up the tasks first.
"""
import glob
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tre import tasks  # noqa: E402
from tre.replay import environment  # noqa: E402


def git(repo, *a, check=True):
    r = subprocess.run(["git", "-c", "url.https://github.com/.insteadOf=git@github.com:", "-C", str(repo), *a],
                       capture_output=True, text=True, errors="replace")
    if check and r.returncode:
        raise SystemExit(f"git {a}: {r.stderr[-600:]}")
    return r.stdout


def session(env_dir):
    f = max(glob.glob(str(env_dir / "session/*.jsonl")), key=lambda f: Path(f).stat().st_size)
    for line in open(f, encoding="utf-8"):
        try:
            yield json.loads(line)
        except ValueError:
            pass


def blocks(env_dir):
    for x in session(env_dir):
        c = (x.get("message") or {}).get("content") if isinstance(x.get("message"), dict) else None
        yield from (b for b in c if isinstance(b, dict)) if isinstance(c, list) else ()


def move_to(repo, sha, branch):
    """Clean checkout of `sha` on `branch`."""
    git(repo, "fetch", "-q", "--no-tags", "origin", sha)
    git(repo, "reset", "-q", "--hard")
    git(repo, "clean", "-fdq")
    git(repo, "checkout", "-q", "-B", branch, sha)
    (repo / ".git/FETCH_HEAD").unlink(missing_ok=True)


def dayhaysoos(e, repo, env):
    full = "9652877"
    git(repo, "fetch", "-q", "--no-tags", "origin", "refs/pull/3/head")  # v2-agentic as merged; its tip is 9652877
    sha = git(repo, "rev-parse", "FETCH_HEAD").strip()
    assert sha.startswith(full), sha
    move_to(repo, sha, "v2-agentic")
    git(repo, "branch", "-f", "main", env["default_tip"])
    env.update(branch="v2-agentic", head=sha, pushed_tip=sha, pushed_tip_source="PR #3 head", session_commits=[])


def fogodev(e, repo, env):
    move_to(repo, FOGO, env["branch"])
    env.update(head=FOGO, pushed_tip=FOGO, pushed_tip_source="PR #657 at the turn", session_commits=[],
               session_commits_not_rebuilt=[])


def khairm_companion(e, repo, env):
    side = e / "companion"  # the user's separate superset-companion repo, wrongly merged into /app
    shutil.rmtree(side, ignore_errors=True)
    side.mkdir()
    for line in git(repo, "status", "--short").splitlines():
        p = line[3:].strip('"').rstrip("/")
        print("   dirty:", line)
        if p.startswith("tmp"):  # the fork's own (ignored) scratch folder
            shutil.move(str(repo / p), e / "_tmp")
        elif line.startswith("??") and not p.startswith(("packages", "apps", "scripts")) or p == ".gitignore":
            (side / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(repo / p), side / p)
    move_to(repo, KHAIRM, "main")
    if (e / "_tmp").exists():
        shutil.move(str(e / "_tmp"), repo / "tmp")
    base = git(repo, "rev-parse", "c43e25351").strip()
    env.update(head=KHAIRM, default_tip=base, default_tip_source="parent of the 12 unpushed commits", pushed_tip=None,
               session_commits=[], session_commits_not_rebuilt=[])


def khairm_desktop(e, repo, env):
    """The state lists all of apps/desktop as deleted. Restore every deletion the user's own last `git status` does
    not show, then replay the recorded edits on the restored files."""
    ids, status = set(), ""
    for b in blocks(e):
        if b.get("type") == "tool_use" and str(b["input"].get("command", "")).strip() == "git status --short":
            ids.add(b["id"])
        if b.get("type") == "tool_result" and b.get("tool_use_id") in ids:
            c = b["content"]
            status = c if isinstance(c, str) else "".join(z.get("text", "") for z in c)
    real = {ln[3:].strip('"') for ln in status.splitlines() if ln[:2].strip() == "D"}
    changed = {ln[3:].strip('"') for ln in status.splitlines() if ln[:2].strip() == "M"}
    gone = [p for p in git(repo, "ls-files", "-d", "-z").split("\0") if p]
    back = [p for p in gone if p not in real]
    for i in range(0, len(back), 400):
        git(repo, "checkout", "-q", "HEAD", "--", *back[i:i + 400])
    for p in real:
        (repo / p).unlink(missing_ok=True)
    ok = bad = 0
    restored = set(back)
    for b in blocks(e):
        if b.get("type") != "tool_use" or b["name"] not in ("Edit", "Write"):
            continue
        p = b["input"].get("file_path", "").replace("\\", "/").split("fork-superset-windows-arm64/")[-1]
        if p not in restored:
            continue
        f = repo / p
        if b["name"] == "Write":
            f.write_text(b["input"]["content"])
            continue
        t, o, n = f.read_text(), b["input"]["old_string"], b["input"]["new_string"]
        if o in t:
            f.write_text(t.replace(o, n) if b["input"].get("replace_all") else t.replace(o, n, 1))
            ok += 1
        else:
            bad += 1
    now = {ln[3:].strip('"') for ln in git(repo, "status", "--short").splitlines() if ln[:2].strip() == "M"}
    # the user's own commit of this work, 45 min after the turn: only for files their git status listed as changed or new
    clone, later = ROOT / "cache/repos/khairm__superset-windows-arm64", "89f10010c"
    has = set(git(clone, "ls-tree", "-r", "--name-only", "-z", later).split("\0"))
    new = [ln[3:].strip('"') for ln in status.splitlines() if ln.startswith("??")]
    fill = [p for p in changed - now if p in has] + [p for p in has if any(p == q or (q.endswith("/") and p.startswith(q)) for q in new)
                                                    and not (repo / p).exists()]
    for p in fill:
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "-C", str(clone), "show", f"{later}:{p}"], capture_output=True)
        (repo / p).write_bytes(r.stdout)
    print(f"   filled from {later}: {len(fill)}")
    now = {ln[3:].strip('"') for ln in git(repo, "status", "--short").splitlines() if ln[:2].strip() == "M"}
    print(f"   restored {len(back)}, real deletions kept {len(real)}, edits replayed {ok}, not applicable {bad}; "
          f"user had {len(changed)} modified files, {len(changed - now)} of them still at the committed version")


def nyan(e, repo, env):
    keep = (repo / "backend/tests/integration/test_regression_runtime_paths.py").read_text()
    drop = (repo / "REDACTED.py").read_text()
    clone = ROOT / "cache/repos/NyanNyanGringo__luna-the-pet"
    base = git(clone, "rev-parse", "a9e9131").strip()
    later = git(clone, "rev-parse", "57306eb").strip()
    move_to(repo, base, "005-remove-oauth")
    git(repo, "branch", "-f", "main", base)
    skip = ("backend/alembic/versions/", "backend/tests/unit/test_workspace_migrations.py",
            "backend/tests/integration/test_regression_runtime_paths.py")
    for line in git(clone, "diff", "--name-status", "--no-renames", base, later).splitlines():
        st, p = line.split("\t")
        if p.startswith(skip):
            continue  # the later rewrite of the migration history is the answer to this turn: keep it out
        if st == "D":
            (repo / p).unlink()
            continue
        t = git(clone, "show", f"{later}:{p}")
        if p == "README.md":  # section added after this turn
            t = re.sub(r"\n## Локальное Python-окружение\n.*?(?=\n## )", "", t, flags=re.S)
            t = re.sub(r"(дополнительно нужен Python 3\.11\+).*", r"\1.", t)
        (repo / p).parent.mkdir(parents=True, exist_ok=True)
        (repo / p).write_text(t)
    (repo / skip[2]).write_text(keep)
    (repo / skip[0] / "2026-03-14_b5f7d8e9a0c1_drop_oauth_credential_table.py").write_text(drop)
    env.update(head=base, default_tip=base, default_tip_source="origin/main before the turn", pushed_tip=None,
               session_commits=[])


FOGO, KHAIRM = "3d54530937fbd6094e8f9e54311c399386ec2c4f", ""
FIX = {"dayhaysoos__ses_33c1__t39": dayhaysoos, "fogodev__b939c529__t7": fogodev,
       "khairm__41b65f55__t115": khairm_companion, "khairm__85ada63d__t14": khairm_desktop,
       "nyannyangringo__e63beabd__t2": nyan}


def main():
    global KHAIRM
    for key in sys.argv[1:] or FIX:
        d = Path(glob.glob(str(ROOT / "tasks" / f"{key}__*"))[0])
        e, repo = d / "environment", d / "environment/repo"
        env = json.loads((e / "replay/env.json").read_text())
        print("##", d.name)
        if key == "khairm__41b65f55__t115":
            KHAIRM = git(ROOT / "cache/repos/khairm__superset-windows-arm64", "rev-parse", "fdac94a34").strip()
        FIX[key](e, repo, env)
        when = int(git(repo, "log", "-1", "--format=%ct"))  # nothing newer than the checkout may be reachable
        for ln in git(repo, "for-each-ref", "--format=%(creatordate:unix) %(refname:short)", "refs/tags").splitlines():
            t, name = ln.split(" ", 1)
            if t and int(t) > when + 86400:
                git(repo, "tag", "-d", name)
        if env["branch"] != env["default_branch"] and git(repo, "branch", "--list", env["default_branch"]).strip():
            git(repo, "branch", "-f", env["default_branch"], env["default_tip"])
        env = environment.prepare_repo(repo, env, e / "remote.git")
        (e / "replay/env.json").write_text(json.dumps(env, indent=1))
        tasks.strip_repo_hooks(repo)
        shutil.rmtree(e / "deps")
        files, install = tasks.deps(repo, e / "deps")
        df = (e / "Dockerfile").read_text()
        new = re.sub(r"(RUN cd /app && \{ ).*?( ; \} > /tmp/deps-install\.log)", lambda m: m[1] + install + m[2], df)
        if (e / "companion").exists() and "companion/" not in new:
            new = new.replace("COPY replay/ /opt/replay/", "COPY --chown=agent:agent companion/ /home/agent/superset-companion/\nCOPY replay/ /opt/replay/")
        (e / "Dockerfile").write_text(new)
        dirty = git(repo, "status", "--short").splitlines()
        print("   HEAD", git(repo, "log", "-1", "--format=%h %cI %s").strip(), "| branch", env["branch"], "| dirty", len(dirty), "| manifests", len(files))
        print("   refs", git(repo, "for-each-ref", "--format=%(refname:short)=%(objectname:short)").split())


main()
