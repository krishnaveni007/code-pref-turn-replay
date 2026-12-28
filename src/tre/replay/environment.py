"""Build one point's replay environment (host side), and the root start script run inside the container.

Layout produced in OUT (copied into the image by the Harbor task in Phase 3; mounted by the Phase 2 smoke test):
  repo/                 the materialized repo, prepared: HEAD advanced to the last pushed commit where the evidence
                        says so (tre.replay.head), original branch, git identity, origin = the GitHub URL,
                        origin/<default> and origin/<branch> as of the turn, session commits rebuilt (-> /app)
  remote.git/           bare proxy remote; objects shared with /app via alternates; nothing later than HEAD
                        (-> /srv/git/remote.git, writable by the agent: pushes land here and are logged)
  replay/               env.json, recordings.json, broker.py, shell_parse.py, blocked.py (-> /opt/replay, root 0700)
  bin/client            CLI shim installed as gh / gt / ssh / ... (-> /usr/local/bin/<name>)
  mcp/stub.py, mcp.json MCP stubs: the original servers + replay_web (-> /usr/local/lib/mcp-servers, /etc/replay)
  start.sh              root: /etc/hosts redirects, git config, start broker + blocked listener, placeholders

Counters (stub_hits / stub_misses / git_proxy_ops / blocked_calls) come from the logs in /logs/agent/replay via
`broker.counters`.
"""

from __future__ import annotations

import json
import os
import pathlib
import shlex
import shutil
import subprocess

from tre.replay import head, recordings

HERE = pathlib.Path(__file__).resolve().parent
LOG_DIR = "/logs/agent/replay"
BROKER_PORT = 7777
REDIRECTED_HOSTS = ["github.com", "api.github.com", "raw.githubusercontent.com", "codeload.github.com",
                    "objects.githubusercontent.com", "uploads.github.com", "gist.github.com", "app.graphite.dev",
                    "api.graphite.dev", "api.linear.app", "linear.app", "mcp.linear.app"]
DUMMY_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----\n"
CLAUDE_FLAGS = ["--mcp-config", "/etc/replay/mcp.json", "--strict-mcp-config", "--disallowedTools", "WebFetch",
                "WebSearch"]


def _git(repo, *a, check=True):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=check).stdout.strip()


def recover_sha(repo: pathlib.Path, c: dict) -> str | None:
    """Re-date the rebuilt commit so its sha equals the recorded one, when tree, parent, identity and message match.

    Searches commit times from 3 minutes before to 10 s after the transcript timestamp, over all UTC offsets on a
    15-minute grid, with author date = committer date. Returns the sha on success (HEAD moved to it), else None."""
    import hashlib
    from datetime import datetime
    if not (c.get("short") and c.get("time")):
        return None
    raw = subprocess.run(["git", "-C", str(repo), "cat-file", "commit", "HEAD"], capture_output=True).stdout
    head, _, msg = raw.partition(b"\n\n")
    hdr = head.split(b"\n")
    who = {k: line.split(b" ", 1)[1].rsplit(b" ", 2)[0] for line in hdr for k in (b"author", b"committer")
           if line.startswith(k + b" ")}
    rest = [line for line in hdr if not line.startswith((b"author ", b"committer "))]
    t0 = int(datetime.fromisoformat(c["time"].replace("Z", "+00:00")).timestamp())
    want = c["short"].encode()
    for dt in range(-180, 11):
        t = str(t0 + dt).encode()
        for q in range(-48, 57):
            tz = f"{'+' if q >= 0 else '-'}{abs(q) * 15 // 60:02d}{abs(q) * 15 % 60:02d}".encode()
            body = b"\n".join(rest + [b"author " + who[b"author"] + b" " + t + b" " + tz,
                                     b"committer " + who[b"committer"] + b" " + t + b" " + tz]) + b"\n\n" + msg
            sha = hashlib.sha1(b"commit %d\0" % len(body) + body).hexdigest()
            if sha.encode().startswith(want):
                obj = subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"],
                                     input=body, capture_output=True).stdout.decode().strip()
                _git(repo, "reset", "-q", "--soft", obj)
                return obj
    return None


def refs_for(env: dict) -> list[tuple[str, str]]:
    """(branch, sha) pairs the proxy remote and origin/* carry: default branch at its turn-time tip, the session
    branch at its pushed tip (which takes precedence when both are the same branch)."""
    d, b = env["default_branch"], env["branch"]
    refs = {}
    if env.get("default_tip"):
        refs[d] = env["default_tip"]
    if env.get("pushed_tip"):
        refs[b] = env["pushed_tip"]
    return list(refs.items())


def prepare_repo(repo: pathlib.Path, env: dict, bare: pathlib.Path) -> dict:
    """Branch, identity, rebuilt session commits, origin refs and the bare proxy remote. Returns the env with
    `pushed_tip` resolved."""
    b, d = env["branch"], env["default_branch"]
    if _git(repo, "rev-parse", "--abbrev-ref", "HEAD") != b:
        _git(repo, "checkout", "-q", "-B", b)
    if env["identity"]["name"]:
        _git(repo, "config", "user.name", env["identity"]["name"])
        _git(repo, "config", "user.email", env["identity"]["email"])
    synth = []
    for c in env.get("session_commits", []):
        if c["all"]:
            _git(repo, "add", "-A")
        else:
            _git(repo, "add", "-A", "--", *c["files"], check=False)
        dates = {"GIT_AUTHOR_DATE": c["time"], "GIT_COMMITTER_DATE": c["time"]} if c.get("time") else {}
        r = subprocess.run(["git", "-C", str(repo), "commit", "-q", "--no-verify", "-m", c["message"]],
                           capture_output=True, text=True, env={**os.environ, **dates})
        synth.append((recover_sha(repo, c) or _git(repo, "rev-parse", "HEAD")) if r.returncode == 0 else None)
    pushed, source = env.get("pushed_tip"), env.get("pushed_tip_source")
    if pushed and pushed.startswith("SYNTH:"):
        pushed = synth[int(pushed.split(":")[1])]
        if pushed is None and env.get("branch_fallback_tip"):  # rebuilt commit was empty: content already in HEAD
            pushed, source = env["branch_fallback_tip"], "fallback: merge-base(HEAD, origin/branch at turn time)"
    env = {**env, "pushed_tip": pushed, "pushed_tip_source": source if pushed else None}
    remotes = _git(repo, "remote").split()
    if "origin" in remotes:
        _git(repo, "remote", "set-url", "origin", env["remote_url"])
    else:
        _git(repo, "remote", "add", "origin", env["remote_url"])
    for ref in _git(repo, "for-each-ref", "--format=%(refname)", "refs/remotes/origin").split():
        _git(repo, "update-ref", "-d", ref)  # today's remote refs from the clone must not be visible
    if bare.exists():
        shutil.rmtree(bare)
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    (bare / "objects/info/alternates").write_text(f"{env['container_cwd']}/.git/objects\n")
    (bare / "HEAD").write_text(f"ref: refs/heads/{d}\n")
    # A list, not a dict keyed by name: on the default branch d == b, and a dict let the (usually None) pushed tip
    # overwrite the default tip, leaving the proxy remote and origin/<default> empty (fetch pruned everything, ls-remote
    # printed nothing). The pushed tip wins over the default tip only when it exists.
    for name, sha in refs_for(env):
        (bare / "refs/heads" / name).parent.mkdir(parents=True, exist_ok=True)
        (bare / "refs/heads" / name).write_text(sha + "\n")
        _git(repo, "update-ref", f"refs/remotes/origin/{name}", sha)
    if env.get("default_tip"):
        _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{d}")
    if env.get("pushed_tip") or (b == d and env.get("default_tip")):
        _git(repo, "config", f"branch.{b}.remote", "origin")
        _git(repo, "config", f"branch.{b}.merge", f"refs/heads/{b}")
    cwd = env["container_cwd"]
    excl = repo / ".git/info/exclude"
    excl.parent.mkdir(parents=True, exist_ok=True)
    for p in env["placeholders"]:
        if p.startswith(cwd + "/"):
            rel = p[len(cwd) + 1:]
            f = repo / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            if not f.exists():
                f.write_text(DUMMY_KEY)
                f.chmod(0o600)
            with open(excl, "a") as fh:
                fh.write(f"/{rel}\n")
    return env


def start_script(env: dict) -> str:
    """Run as root inside the container before the agent starts."""
    q = shlex.quote
    repo = env["repo"]
    lines = [
        "#!/bin/sh",
        "set -e",
        f"mkdir -p {LOG_DIR} && chmod 1777 {LOG_DIR}",
        *[f"grep -q ' {h}$' /etc/hosts || echo '127.0.0.1 {h}' >> /etc/hosts" for h in REDIRECTED_HOSTS],
        # https remotes of the repo go through the ssh shim and the proxy remote
        f"git config --system url.git@github.com:{repo}.insteadOf https://github.com/{repo}",
        "git config --system --add safe.directory '*'",
        f"cd /opt/replay && nohup python3 broker.py --env env.json --recordings recordings.json --mode rec "
        f"--log-dir {LOG_DIR} --port {BROKER_PORT} > /var/log/replay-broker.log 2>&1 &",
        f"nohup python3 /opt/replay/blocked.py {LOG_DIR} > /var/log/replay-blocked.log 2>&1 &",
        f"for i in $(seq 50); do python3 -c \"import socket; socket.create_connection(('127.0.0.1', {BROKER_PORT}), "
        f"0.2)\" 2>/dev/null && break; sleep 0.1; done",
    ]
    if env.get("home_link"):
        link = q(env["home_link"])
        cwd = q(env["container_cwd"])
        lines.append(f"mkdir -p \"$(dirname {link})\" && {{ [ -e {link} ] || ln -s {cwd} {link}; }}")
    for p in env["placeholders"]:
        if not p.startswith(env["container_cwd"] + "/"):
            lines.append(f"mkdir -p \"$(dirname {q(p)})\" && {{ [ -e {q(p)} ] || {{ printf %s {q(DUMMY_KEY)} > {q(p)}; "
                         f"chmod 600 {q(p)}; }}; }}")
    return "\n".join(lines) + "\n"


def build(point, pool: pathlib.Path, repo_dir: pathlib.Path, out: pathlib.Path,
          cache: pathlib.Path | None = None) -> dict:
    """Prepare OUT for one point. `repo_dir` is a fresh materialized repo; it is moved to OUT/repo and modified."""
    out.mkdir(parents=True, exist_ok=True)
    rp = out / "replay"
    adv = head.decide(point, cache / point.repo_id.replace("/", "__")) if cache else None
    if adv:
        head.apply(repo_dir, adv)  # before recordings: env.json's head, origin refs and session commits follow it
    env = recordings.for_point(point, pool, repo_dir, rp, cache)
    env["head_advanced"] = adv.as_dict() if adv else None
    if repo_dir.resolve() != (out / "repo").resolve():
        if (out / "repo").exists():
            shutil.rmtree(out / "repo")
        shutil.move(str(repo_dir), out / "repo")
    env = prepare_repo(out / "repo", env, out / "remote.git")
    (rp / "env.json").write_text(json.dumps(env, indent=1))
    for f in ("broker.py", "shell_parse.py", "blocked.py"):
        shutil.copy(HERE / f, rp / f)
    (out / "bin").mkdir(exist_ok=True)
    (out / "bin" / "client").write_text((HERE / "client.py").read_text().replace("__REPO__", env["repo"])
                                      .replace('"__LOGIN__"', json.dumps(env.get("gh_login") or "user")))
    os.chmod(out / "bin" / "client", 0o755)
    (out / "mcp").mkdir(exist_ok=True)
    shutil.copy(HERE / "mcp_stub.py", out / "mcp" / "stub.py")
    servers = {v["name"]: {"type": "stdio", "command": "python3", "args": ["/usr/local/lib/mcp-servers/stub.py", s]}
               for s, v in env["mcp_servers"].items()}
    (out / "mcp" / "mcp.json").write_text(json.dumps({"mcpServers": servers}, indent=1))
    (out / "start.sh").write_text(start_script(env))
    os.chmod(out / "start.sh", 0o755)
    return env
