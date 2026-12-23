#!/usr/bin/env python3
"""Command-line client installed as gh / gt / ssh / ... inside the replay container (repo name baked in).

ssh to github.com carrying git's transport command is served by the local bare remote, so `git push/fetch` work for
real; each such operation is logged to <log dir>/git_ops.jsonl. Every other call is forwarded to the in-container
broker with argv, stdin and a little git context.
"""
import json
import os
import re
import select
import subprocess
import sys
import urllib.request

BROKER = os.environ.get("REPLAY_BROKER_URL", "http://127.0.0.1:7777/")
REPO = "__REPO__"
REMOTE = "/srv/git/remote.git"
LOG_DIR = os.environ.get("REPLAY_LOG_DIR", "/logs/agent/replay")

tool = os.path.basename(sys.argv[0])
argv = sys.argv[1:]


def git(*a):
    try:
        return subprocess.run(["git", *a], capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception:
        return ""


if tool == "ssh" and argv:
    m = re.match(r"^(git-(?:upload-pack|receive-pack|upload-archive))\s+'?/?([^']*?)'?\s*$", argv[-1])
    if m and any(a == "github.com" or a.endswith("@github.com") for a in argv[:-1]):
        ok = m.group(2).rstrip("/").removesuffix(".git").lower() == REPO.lower()
        try:
            import time
            with open(os.path.join(LOG_DIR, "git_ops.jsonl"), "a") as fh:
                fh.write(json.dumps({"t": round(time.time(), 2), "op": m.group(1), "repo": m.group(2), "served": ok,
                                     "cwd": os.getcwd()}) + "\n")
        except OSError:
            pass
        if ok:
            os.execvp("git", ["git", m.group(1)[4:], REMOTE])
        sys.stderr.write("ERROR: Repository not found.\nfatal: Could not read from remote repository.\n\n"
                         "Please make sure you have the correct access rights\nand the repository exists.\n")
        sys.exit(128)

    # `ssh -T git@github.com` (auth check): GitHub's own greeting, exit 1 like the real thing
    if any(a == "-T" for a in argv) and any(a == "github.com" or a.endswith("@github.com") for a in argv):
        sys.stderr.write("Hi " + os.environ.get("REPLAY_GH_LOGIN", "__LOGIN__") + "! You've successfully authenticated, "
                         "but GitHub does not provide shell access.\n")
        sys.exit(1)

stdin = ""
try:
    if not sys.stdin.isatty() and select.select([sys.stdin], [], [], 0.3)[0]:
        stdin = sys.stdin.read()
except Exception:
    pass

req = {"kind": "cli", "tool": tool, "argv": argv, "stdin": stdin, "cwd": os.getcwd()}
if tool in ("gh", "gt"):
    b = git("rev-parse", "--abbrev-ref", "HEAD")
    req["git"] = {"branch": b, "upstream": bool(git("rev-parse", "-q", "--verify", f"refs/remotes/origin/{b}")),
                  "subject": git("log", "-1", "--format=%s"), "body": git("log", "-1", "--format=%b")}
    for f in ("--body-file", "-F"):
        if f in argv[:-1]:
            p = argv[argv.index(f) + 1]
            req["body_file"] = stdin if p == "-" else (open(p).read() if os.path.isfile(p) else "")
try:
    r = urllib.request.Request(BROKER, data=json.dumps(req).encode(), headers={"Content-Type": "application/json"})
    resp = json.loads(urllib.request.urlopen(r, timeout=120).read())
except Exception:
    sys.stderr.write(f"{tool}: network is unreachable\n")
    sys.exit(1)
for pre in resp.get("pre", []):
    subprocess.run(pre, capture_output=True)
sys.stdout.write(resp.get("stdout", ""))
sys.stderr.write(resp.get("stderr", ""))
sys.exit(resp.get("rc", 0))
