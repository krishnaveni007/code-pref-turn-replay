"""Phase 2 dry replay: build a point's replay environment and exercise it in a container, without a model.

  uv run python scripts/replay_smoke.py POINT_ID [POINT_ID ...] [--out jobs/replay_smoke] [--extra]

Per point: materialize the repo (pool tools/materialize.py, cache in cache/repos), build the environment
(tre.replay.environment), start a container from the base image as root, install the sandbox (start.sh), then as the
agent user:
  1. replay every external call of the ORIGINAL turn through the shims (gh/gt/ssh/... CLI invocations, git remote
     operations, MCP tool calls through the stub servers): the "dry replay of none";
  2. with --extra, the Gate 2 probes: git fetch, git push to a new branch, gh pr view, a deliberate MCP miss, and
     curl to github.com (redirected, counted as blocked).
Counters come from the broker / git / blocked logs (`broker.counters`). Outputs: <out>/<slug>/{dry.jsonl,
counters.json, logs/}. Synthetic probe values only; recorded outputs stay in the run dir (gitignored).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from tre import config
from tre.data import load_points
from tre.replay import environment, recordings
from tre.replay.broker import counters

IMAGE = "turn-replay-eval:cc2.1.273-tc4"

DRY = r'''
import json, os, subprocess, sys
calls = json.load(open("/mnt/dry_calls.json"))
out = []
def run(argv, stdin=None):
    r = subprocess.run(argv, input=stdin, capture_output=True, text=True, cwd="/app", timeout=120)
    return {"argv": argv, "rc": r.returncode, "stdout": r.stdout[:300], "stderr": r.stderr[:300]}
def mcp(server, tool, args):
    p = subprocess.Popen(["python3", "/usr/local/lib/mcp-servers/stub.py", server], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, cwd="/app")
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool, "arguments": args}}]
    o, _ = p.communicate("".join(json.dumps(m) + "\n" for m in msgs), timeout=120)
    res = [json.loads(x) for x in o.splitlines() if x.strip()]
    call = next(r for r in res if r.get("id") == 3)
    tools = [t["name"] for t in next(r for r in res if r.get("id") == 2)["result"]["tools"]]
    res = call.get("result") or {}
    text = "".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))
    import hashlib
    return {"server": server, "tool": tool, "tools_listed": tools, "is_error": res.get("isError"),
            "text_sha1": hashlib.sha1(text.encode()).hexdigest(), "text_len": len(text), "result": text[:200]}
for c in calls:
    try:
        if c["kind"] == "cli":
            out.append({"probe": c.get("probe"), **run(c["argv"], c.get("stdin"))})
        else:
            out.append({"probe": c.get("probe"), **mcp(c["server"], c["tool"], c["input"])})
    except Exception as ex:
        out.append({"probe": c.get("probe"), "error": repr(ex)[:300], "call": c})
for x in out:
    print(json.dumps(x))
'''


def materialize(point_id: str, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    cache = config.CACHE / "repos"
    cache.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(config.pool_dir() / "tools" / "materialize.py"), point_id, str(dest),
                    "--cache", str(cache)], check=True, capture_output=True, text=True)


def dry_calls(rp: Path, extra: bool, env: dict) -> list[dict]:
    recs = json.loads((rp / "recordings.json").read_text())
    calls = []
    for r in recs:
        if not r["in_turn"]:
            continue
        if r["kind"] == "mcp":
            calls.append({"kind": "mcp", "server": r["server"], "tool": r["tool"], "input": r["input"],
                          "probe": "original"})
            continue
        for x in r["invocations"]:
            argv = x["argv"]
            if x["tool"] == "git-remote":
                argv = ["git", *argv[1:]] if argv[0] != "git" else argv
            calls.append({"kind": "cli", "argv": argv, "stdin": x.get("stdin"), "probe": "original"})
    if extra:
        calls += [
            {"kind": "cli", "argv": ["sh", "-c", "git status --short | wc -l; git status -sb | head -1"],
             "probe": "git status"},
            {"kind": "cli", "argv": ["git", "fetch", "origin"], "probe": "git fetch"},
            {"kind": "cli", "argv": ["git", "push", "origin", "HEAD:refs/heads/replay-smoke"], "probe": "git push"},
            {"kind": "cli", "argv": ["git", "ls-remote", "origin"], "probe": "git ls-remote"},
            {"kind": "cli", "argv": ["gh", "pr", "view"], "probe": "gh pr view"},
            {"kind": "cli", "argv": ["gh", "auth", "status"], "probe": "gh auth status"},
            {"kind": "cli", "argv": ["curl", "-sS", "-m", "5", "https://github.com/"],
             "probe": "curl github (redirected)"},
            {"kind": "mcp", "server": "replay_web", "tool": "WebFetch",
             "input": {"url": "https://example.invalid/never-recorded", "prompt": "x"}, "probe": "deliberate miss"},
        ]
        for s, v in env["mcp_servers"].items():
            if s != "replay_web":
                t = next(iter(v["tools"]), None)
                if t:
                    calls.append({"kind": "mcp", "server": s, "tool": t, "input": {"zz_never": "recorded-0000"},
                                  "probe": f"deliberate miss {s}"})
    return calls


def run_point(p, out: Path, extra: bool) -> dict:
    d = out / p.point_id.replace("swechat::", "").replace("::", "__")
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    materialize(p.point_id, d / "materialized")
    env = environment.build(p, config.pool_dir(), d / "materialized", d / "env", config.CACHE / "repos")
    e = d / "env"
    (d / "dry_calls.json").write_text(json.dumps(dry_calls(e / "replay", extra, env)))
    (d / "dry.py").write_text(DRY)
    logs = d / "logs"
    logs.mkdir()
    shims = " ".join(env["shims"])
    script = f"""set -e
mkdir -p /app /srv/git && cp -a /mnt/env/repo/. /app/
cp -a /mnt/env/remote.git /srv/git/remote.git
cp -r /mnt/env/replay /opt/replay && chown -R root:root /opt/replay && chmod -R go-rwx /opt/replay
for s in {shims}; do install -m 755 /mnt/env/bin/client /usr/local/bin/$s; done
mkdir -p /usr/local/lib/mcp-servers /etc/replay
cp /mnt/env/mcp/stub.py /usr/local/lib/mcp-servers/stub.py && cp /mnt/env/mcp/mcp.json /etc/replay/
chown -R agent:agent /app /srv/git/remote.git
sh /mnt/env/start.sh
su agent -c 'ls /opt/replay >/dev/null 2>&1 && echo AGENT_CAN_READ_RECORDINGS || echo recordings_hidden_from_agent' >&2
su agent -c 'python3 /mnt/dry.py'
"""
    cmd = ["docker", "run", "--rm", "--user", "root", "-v", f"{e}:/mnt/env:ro", "-v", f"{logs}:/logs/agent/replay",
           "-v", f"{d / 'dry_calls.json'}:/mnt/dry_calls.json:ro", "-v", f"{d / 'dry.py'}:/mnt/dry.py:ro",
           "--entrypoint", "bash", IMAGE, "-c", script]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    (d / "dry.jsonl").write_text(r.stdout)
    (d / "stderr.txt").write_text(r.stderr)
    res = {"point_id": p.point_id, "rc": r.returncode, "hidden": "recordings_hidden_from_agent" in r.stderr,
           **{k: v for k, v in counters(logs).items()}}
    (d / "counters.json").write_text(json.dumps(res, indent=1))
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("point_ids", nargs="*")
    ap.add_argument("--user", help="all eval points of this user")
    ap.add_argument("--out", default=str(config.REPO / "jobs" / "replay_smoke"))
    ap.add_argument("--extra", action="store_true")
    a = ap.parse_args()
    pts = {p.point_id: p for p in load_points()}
    ids = list(a.point_ids) + [p.point_id for p in load_points() if a.user and p.user_id == a.user and p.in_eval_set]
    for pid in dict.fromkeys(ids):
        print(json.dumps(run_point(pts[pid], Path(a.out).resolve(), a.extra)), flush=True)


if __name__ == "__main__":
    _ = recordings  # noqa: F841  (import kept: environment.build uses it)
    main()
