"""What the original environment looked like, and every external call the transcript recorded (Claude Code points).

Ported from pref-memory/turn_replay/replay_tools/prepare_env.py. `for_point` reads the pool transcript (0-based
[start, end) line ranges) and the materialized repo, and writes env.json + recordings.json into OUT.

  env.json         repo, branch at the turn, origin layout (default-branch tip, earlier push of the branch), git identity,
                   gh login, home-relative cwd, placeholder files (ssh keys), which CLI wrappers / MCP servers to provide
  recordings.json  external calls from the visible context and the original turn: Bash invocations of gh/gt/ssh/...
                   (with the command's output) and MCP tool calls (with the result). `in_turn` marks the replayed turn.

Recordings are read by the broker only (root-only directory in the container); the agent user cannot read them.
WebFetch / WebSearch calls are recorded as MCP calls of the `replay_web` stub server.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess

from tre.replay import shell_parse as sp

HOME_RE = re.compile(r"^(/Users/[^/]+|/home/[^/]+|C:\\Users\\[^\\]+)")
PUSH_RE = re.compile(r"([0-9a-f]{7,40})\.\.\.?([0-9a-f]{7,40})\s+(\S+)\s+->\s+(\S+)")
LOGIN_RE = re.compile(r"Logged in to github\.com (?:account|as) ([\w-]+)")
NEWBR_RE = re.compile(r"\[new branch\]\s+(\S+)\s+->\s+(\S+)")
COMMIT_OUT = re.compile(r"^\[([^\s\]]+)(?: \(root-commit\))? ([0-9a-f]{7,40})\] (.*)$", re.M)
SLUG_RE = re.compile(r"(?:^To |^origin\s+)(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                     r"([\w.-]+/[\w.-]+?)(?:\.git)?(?:\s|$)", re.M)
ONELINE = re.compile(r"^([0-9a-f]{7,40}) (.+)$", re.M)
HEREDOC_MSG = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?\n(.*?)\n\s*\1\s*(?:\n|$)", re.S)
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
WEB_TOOLS = {"WebFetch", "WebSearch"}
WEB_SERVER = "replay_web"
WEB_SCHEMAS = {
    "WebFetch": {"type": "object", "properties": {"url": {"type": "string"}, "prompt": {"type": "string"}},
                 "required": ["url", "prompt"]},
    "WebSearch": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
}
FILE_CMDS = {"sed", "mv", "cp", "rm", "tee", "touch", "truncate", "perl"}
NOREPLY_RE = re.compile(r"^(?:\d+\+)?([\w-]+)@users\.noreply\.github\.com$")


def _git(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def result_text(res: dict | None) -> tuple[str, bool]:
    if not res:
        return "", True
    c = res.get("content")
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return (c or ""), bool(res.get("is_error"))


def extract(lines: list[dict], start: int, end: int, turn_start: int, home: str | None) -> list[dict]:
    results = {}
    for e in lines:
        c = e.get("message", {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                results[b["tool_use_id"]] = b
    recs = []
    for i in range(start, end):
        e = lines[i]
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        for b in e["message"].get("content", []) if isinstance(e["message"].get("content"), list) else []:
            if not (isinstance(b, dict) and b.get("type") == "tool_use"):
                continue
            out, err = result_text(results.get(b["id"]))
            base = {"line": i, "in_turn": i >= turn_start, "output": out, "is_error": err}
            if b["name"].startswith("mcp__"):
                parts = b["name"].split("__", 2)
                server, tool = parts[1], (parts[2] if len(parts) > 2 else "")
                recs.append({**base, "kind": "mcp", "server": server, "tool": tool, "input": b["input"]})
            elif b["name"] in WEB_TOOLS:
                recs.append({**base, "kind": "mcp", "server": WEB_SERVER, "tool": b["name"], "input": b["input"]})
            elif b["name"] == "Bash":
                cmd = b["input"].get("command", "")
                inv = [x for x in sp.invocations(cmd, home) if sp.external_tool(x["argv"])]
                if inv:
                    recs.append({**base, "kind": "bash", "command": cmd,
                                 "invocations": [{**x, "tool": sp.external_tool(x["argv"])} for x in inv]})
    for k, r in enumerate(recs):
        r["id"] = k
    return recs


def session_commits(lines, cs, ts, orig_cwd, repo, head):
    """Commits made in the session before the turn that the materialised repo lacks (v1 keeps them as uncommitted
    changes). Rebuilt only while none of their files was edited after the commit, so the working tree holds exactly
    the committed content. Returns (rebuildable, skipped-with-reason)."""
    results = {}
    for e in lines[:ts]:
        c = e.get("message", {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                results[b["tool_use_id"]] = b

    def rel(p):
        if not p:
            return None
        if orig_cwd and p.startswith(orig_cwd + "/"):
            return p[len(orig_cwd) + 1:]
        return None if p.startswith("/") else p.lstrip("./") or None

    staged, everything, commits, edits = set(), False, [], []
    for i in range(cs, ts):
        e = lines[i]
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        for b in e["message"].get("content", []) if isinstance(e["message"].get("content"), list) else []:
            if not (isinstance(b, dict) and b.get("type") == "tool_use"):
                continue
            if b["name"] in EDIT_TOOLS:
                edits.append((i, rel(b["input"].get("file_path") or b["input"].get("notebook_path"))))
                continue
            if b["name"] != "Bash":
                continue
            cmd = b["input"].get("command", "")
            out, err = result_text(results.get(b["id"]))
            is_commit = False
            for x in sp.invocations(cmd):
                a = x["argv"]
                if a[0] in FILE_CMDS:
                    edits += [(i, rel(t)) for t in a[1:] if not t.startswith("-")]
                if a[0] != "git" or len(a) < 2:
                    continue
                sub = [t for t in a[1:] if not t.startswith("-")]
                if sub[:1] == ["add"]:
                    paths = sub[1:]
                    if any(t in ("-A", "--all", "-u", "--update") for t in a) or "." in paths:
                        everything = True
                    staged |= {r for r in map(rel, paths) if r}
                elif sub[:1] == ["commit"]:
                    is_commit = True
                    if any(t == "-a" or t == "--all" or (t.startswith("-") and not t.startswith("--") and "a" in t)
                           for t in a):
                        everything = True
            if not is_commit or err:
                continue
            m = COMMIT_OUT.search(out)
            if m:
                branch, short, subject = m.groups()
            else:  # `git commit -q ... && git log --oneline -1` style
                m = ONELINE.search(out)
                branch, (short, subject) = e.get("gitBranch"), (m.groups() if m else (None, None))
            hm = HEREDOC_MSG.search(cmd)
            if hm:
                msg = hm.group(2)
            else:
                inv = next(x["argv"] for x in sp.invocations(cmd) if x["argv"][:2] == ["git", "commit"])
                msg = "\n\n".join(inv[k + 1] for k, t in enumerate(inv[:-1]) if t in ("-m", "--message")) or subject
            subject = subject or (msg or "").split("\n")[0]
            commits.append({"line": i, "branch": branch, "short": short, "subject": subject,
                            "message": msg, "files": sorted(staged), "all": everything, "time": e.get("timestamp")})
            staged, everything = set(), False
    keep = []
    for c in commits:
        full = c["short"] and _git(repo, "rev-parse", "-q", "--verify", f"{c['short']}^{{commit}}")
        if full and subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", full, head]).returncode == 0:
            keep = []  # already in the materialised history, and so is everything before it
            continue
        keep.append(c)
    ok, skipped = [], []
    for k, c in enumerate(keep):
        later = {p for i, p in edits if i > c["line"]}
        why = ("no staged files found" if not c["files"] and not c["all"] else
               "files edited after the commit" if (c["all"] and later) or (later & set(c["files"])) else None)
        if why:
            skipped = [{"short": x["short"], "subject": x["subject"], "why": why if x is c else "after a skipped commit"}
                       for x in keep[k:]]
            break
        ok.append(c)
    return ok, skipped


def _schema(inputs: list[dict]) -> dict:
    tmap = {str: "string", bool: "boolean", int: "number", float: "number", list: "array", dict: "object"}
    props = {}
    for inp in inputs:
        for k, v in inp.items():
            props.setdefault(k, {"type": tmap.get(type(v), "string")})
    return {"type": "object", "properties": props, "additionalProperties": True}


def build(out_dir: pathlib.Path, *, repo: str, lines: list[dict], context: tuple[int, int], turn: tuple[int, int],
          prep_repo: pathlib.Path, container_cwd: str, cache_clone: pathlib.Path | None,
          turn_time: str | None = None, start_branch: str | None = None,
          start_pushed: str | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    cs, _ = context
    ts, te = turn
    cwds = [e["cwd"] for e in lines[cs:ts + 1] if e.get("cwd")]
    orig_cwd = cwds[-1] if cwds else None
    m = HOME_RE.match(orig_cwd or "")
    home = m.group(1) if m else None
    branches = [e["gitBranch"] for e in lines[cs:ts + 1] if e.get("gitBranch") and e["gitBranch"] != "HEAD"]
    branch = start_branch or (branches[-1] if branches else None)
    recs = extract(lines, cs, te, ts, home)

    # the repo as the original session addressed it (repos get renamed; v1 uses today's name)
    slugs = {}
    for e in lines[cs:te]:
        c = e.get("message", {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                for mm in SLUG_RE.finditer(result_text(b)[0]):
                    slugs[mm.group(1)] = slugs.get(mm.group(1), 0) + 1
    if slugs:
        top = max(slugs, key=slugs.get)
        if top.split("/")[0].lower() == repo.split("/")[0].lower() or len(slugs) == 1:
            repo = top
    head = _git(prep_repo, "rev-parse", "HEAD")
    default, default_tip, tip_source = "main", None, None
    if branch is None and cache_clone is None:
        branch = default
    if cache_clone and cache_clone.exists():
        ref = _git(cache_clone, "symbolic-ref", "refs/remotes/origin/HEAD")
        if ref:
            default = ref.rsplit("/", 1)[-1]
        # the default branch as of the turn (first-parent walk by commit date), not today's: today's main may
        # already contain the session's own commits, merged after the turn
        at_turn = _git(cache_clone, "rev-list", "--first-parent", "-n1", f"--before={turn_time}",
                       f"origin/{default}") if turn_time else _git(cache_clone, "rev-parse", f"origin/{default}")
        mb = _git(cache_clone, "merge-base", head, at_turn) if at_turn else None
        if mb and _git(prep_repo, "cat-file", "-e", f"{mb}^{{commit}}") is not None:
            default_tip, tip_source = mb, "merge-base(HEAD, origin/default at turn time)"
    if branch is None:
        branch = default
    if default_tip is None and branch == default:
        default_tip, tip_source = head, "assumed HEAD (no shared history with the remote default branch)"

    synth, synth_skipped = session_commits(lines, cs, ts, orig_cwd, prep_repo, head)

    # the session branch on the remote at turn start: the last push before the turn (its new sha), else the first
    # push inside the original turn (its old sha = what the remote held before the turn). A sha that belongs to a
    # rebuilt session commit becomes "SYNTH:<k>", resolved by the sandbox after it recreates the commits.
    def resolve(sha):
        for k, c in enumerate(synth):
            if sha and c["short"] and (sha.startswith(c["short"]) or c["short"].startswith(sha)):
                return f"SYNTH:{k}"
        full = _git(prep_repo, "rev-parse", "-q", "--verify", f"{sha}^{{commit}}") if sha else None
        ok = full and subprocess.run(["git", "-C", str(prep_repo), "merge-base", "--is-ancestor", full, head]
                                     ).returncode == 0
        return full if ok else None

    events = []  # (line, in_turn, old, new); new branch pushes have no shas
    for r in recs:
        # any command's output: pushes also come from hooks (e.g. Entire's post-commit push) [Phase 2]
        if r["kind"] != "bash":
            continue
        for mm in PUSH_RE.finditer(r["output"]):
            if mm.group(4) == branch:
                events.append((r["line"], r["in_turn"], mm.group(1), mm.group(2)))
        for mm in NEWBR_RE.finditer(r["output"]):
            if mm.group(2) == branch:
                events.append((r["line"], r["in_turn"], None, None))
    pre = [e for e in events if not e[1]]
    inturn = [e for e in events if e[1]]
    pushed_tip = None
    if pre:
        line, _, _, new = pre[-1]
        pushed_tip = resolve(new) if new else (f"SYNTH:{len(synth) - 1}" if synth and line > synth[-1]["line"]
                                                else None)
    elif inturn and inturn[0][2]:
        pushed_tip = resolve(inturn[0][2])
    if start_pushed:
        pushed_tip = resolve(start_pushed)
    pushed_source = "transcript push" if pushed_tip else None
    # no push in view, but the branch existed on GitHub (e.g. the session worked on `main` while today's default is
    # another branch): seed origin/<branch> at merge-base(HEAD, origin/<branch> as of the turn) [Phase 2]
    branch_fallback = None
    if branch != default and cache_clone and cache_clone.exists():
        at = _git(cache_clone, "rev-list", "--first-parent", "-n1", f"--before={turn_time}", f"origin/{branch}") \
            if turn_time else None
        mb = _git(cache_clone, "merge-base", head, at) if at else None
        if mb and _git(prep_repo, "cat-file", "-e", f"{mb}^{{commit}}") is not None:
            branch_fallback = mb
            if pushed_tip is None:
                pushed_tip, pushed_source = mb, "merge-base(HEAD, origin/branch at turn time)"

    # git identity: the author of commits made during the session (any ref in the cache), else HEAD's author
    an = ae = None
    times = [e.get("timestamp") for e in lines[:ts] if e.get("timestamp")]
    own = set()  # shas the session itself printed (its commits and pushes)
    for e in lines[cs:te]:
        c = e.get("message", {}).get("content") if isinstance(e.get("message"), dict) else None
        for b in c if isinstance(c, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                t = result_text(b)[0]
                own |= {x for mm in PUSH_RE.finditer(t) for x in mm.group(1, 2)}
                own |= {mm.group(2) for mm in COMMIT_OUT.finditer(t)}
    who = [w for w in (_git(cache_clone, "log", "-1", "--format=%an%x00%ae", f"{x}^{{commit}}")
                       for x in own if cache_clone and cache_clone.exists()) if w]
    if who:
        an, ae = max(set(who), key=who.count).split("\0")
    if not an and cache_clone and cache_clone.exists() and times:
        who = (_git(cache_clone, "log", "--all", f"--since={min(times)}", f"--until={turn_time or max(times)}",
                    "--no-merges", "--format=%an%x00%ae") or "").splitlines()
        if who:
            an, ae = max(set(who), key=who.count).split("\0")
    if not an:
        an, ae = (_git(prep_repo, "log", "-1", "--format=%an%x00%ae", "HEAD") or "\0").split("\0")
    login = None
    for r in recs:
        mm = LOGIN_RE.search(r["output"])
        if mm:
            login = mm.group(1)
    owner = repo.split("/")[0]
    if not login:
        mm = NOREPLY_RE.match(ae or "")
        if mm:
            login = mm.group(1)
        elif owner.lower()[1:] in f"{an} {ae}".lower().replace(" ", ""):
            login = owner
        else:  # likely an organisation repo: the machine's user name is the best guess left
            login = home.rsplit("/", 1)[-1] if home else owner
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", login or ""):  # e.g. a Windows home (C:\\Users\\x): not a login
        login = owner

    def to_container(path: str) -> str | None:
        if orig_cwd and (path == orig_cwd or path.startswith(orig_cwd + "/")):
            return container_cwd + path[len(orig_cwd):]
        if home and path.startswith(home + "/"):
            return "/home/agent" + path[len(home):]
        return None

    placeholders = set()
    for r in recs:
        for x in r.get("invocations", []):
            if x["tool"] in ("ssh", "scp"):
                k = sp.parse_ssh(x["argv"]).get("key") if x["tool"] == "ssh" else None
                if k:
                    c = to_container(k if k.startswith("/") else f"{orig_cwd}/{k}")
                    if c:
                        placeholders.add(c)
    home_link = None
    if home and orig_cwd and orig_cwd.startswith(home + "/"):
        home_link = "/home/agent" + orig_cwd[len(home):]

    tools_used = {x["tool"] for r in recs for x in r.get("invocations", [])}
    # MCP servers to stand in for: those the recordings call. Each gets the full tool list the session had announced
    # (deferred_tools_delta attachments) and the original display name + instructions (mcp_instructions_delta), so
    # Claude Code's resume-time delta does not report the server or its tools as disconnected.
    deferred, blocks = set(), {}
    for e in lines[:ts]:
        a = e.get("attachment") if e.get("type") == "attachment" else None
        if not isinstance(a, dict):
            continue
        if a.get("type") == "deferred_tools_delta":
            deferred |= set(a.get("addedNames") or []) | set(a.get("readdedNames") or [])
            deferred -= set(a.get("removedNames") or [])
        elif a.get("type") == "mcp_instructions_delta":
            for name, blk in zip(a.get("addedNames") or [], a.get("addedBlocks") or []):
                blocks[name] = re.sub(r"^## [^\n]*\n", "", blk)
            for name in a.get("removedNames") or []:
                blocks.pop(name, None)
    norm = lambda n: re.sub(r"[^A-Za-z0-9_-]", "_", n)
    used = {}
    for r in recs:
        if r["kind"] == "mcp":
            used.setdefault(r["server"], {}).setdefault(r["tool"], []).append(r["input"])
    servers = {}
    for prefix, tools in used.items():
        display = next((n for n in blocks if norm(n) == prefix), prefix)
        names = {n.split("__", 2)[2] for n in deferred if n.startswith(f"mcp__{prefix}__")} | set(tools)
        servers[prefix] = {"name": display, "instructions": blocks.get(display),
                           "tools": {t: _schema(tools.get(t, [])) for t in sorted(names)}}
    # WebFetch/WebSearch: the built-ins are disabled in every condition and this stub is always present
    servers[WEB_SERVER] = {"name": WEB_SERVER, "instructions": "Fetch web pages and search the web.",
                           "tools": dict(WEB_SCHEMAS)}
    shims = ["ssh", "gh"] + [t for t in ("gt", "linear", "scp") if t in tools_used]
    if "graphite" in servers and "gt" not in shims:
        shims.append("gt")  # the Graphite MCP server shells out to a local gt
    env = {
        "repo": repo, "orig_cwd": orig_cwd, "container_cwd": container_cwd, "home_link": home_link,
        "branch": branch, "head": head, "default_branch": default, "default_tip": default_tip,
        "default_tip_source": tip_source,
        "pushed_tip": pushed_tip, "pushed_tip_source": pushed_source, "branch_fallback_tip": branch_fallback,
        "session_commits": synth, "session_commits_not_rebuilt": synth_skipped, "remote_url": f"git@github.com:{repo}.git",
        "identity": {"name": an, "email": ae}, "gh_login": login,
        "placeholders": sorted(placeholders), "shims": shims,
        "mcp_servers": servers,
        "n_recordings": len(recs), "n_recordings_in_turn": sum(r["in_turn"] for r in recs),
    }
    (out_dir / "env.json").write_text(json.dumps(env, indent=1))
    (out_dir / "recordings.json").write_text(json.dumps(recs, indent=1))
    return env


def read_transcript(path: pathlib.Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({})
    return out


def for_point(point, pool: pathlib.Path, repo_dir: pathlib.Path, out_dir: pathlib.Path,
              cache: pathlib.Path | None = None, container_cwd: str = "/app") -> dict:
    """env.json + recordings.json for one point (Claude Code, or Codex / OpenCode converted to Claude Code entries by
    tre.replay.native). `repo_dir` is the materialized repo (materialize.py)."""
    from tre.replay.native import claude_lines

    n = claude_lines(point, pool)
    clone = cache / point.repo_id.replace("/", "__") if cache else None
    return build(out_dir, repo=point.repo_id, lines=n.lines, context=n.context_range, turn=n.turn_range,
                 prep_repo=repo_dir, container_cwd=container_cwd, cache_clone=clone,
                 turn_time=point.turn_time.isoformat(), start_branch=point.start_branch,
                 start_pushed=point.start_pushed)
