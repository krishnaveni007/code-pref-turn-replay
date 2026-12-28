"""Broker that answers the agent's external calls during one replayed turn.

Runs INSIDE the replay container as root (`python3 broker.py --env ... --recordings ... --log-dir ...`); the
recordings live in a root-only directory, so the agent user cannot read them. The CLI wrappers (gh, gt, ssh, ...) and
the MCP stubs (including `replay_web` for WebFetch/WebSearch) POST each call to 127.0.0.1. Ported from
pref-memory/turn_replay/replay_tools (2026-11-11 pilot). Two modes:

  env  every external call fails the way an unreachable service fails (network error, MCP fetch error), except
       `gh auth status`. Measures what a realistic-looking sandbox alone changes.
  rec  answer from the recorded session:
       - reads: the recorded result of the same operation (same gh/gt subcommand, ssh host, MCP tool), closest by
         token overlap, preferring the replayed turn's own records over earlier history;
       - writes (gh pr create/ready/edit/..., gt submit/track, MCP save_/create_/update_ tools): built from the
         replay's OWN arguments, taking only identifiers (PR number, issue id) from the recording, so the original
         agent's choices (draft, title, body) never leak into the replay;
       - a per-run state, so a read after a write sees it (gh pr view after gh pr create);
       - no usable record: the same failure as in env mode.

Every call is appended to <log-dir>/broker.jsonl with its source: canned | recorded | template | state | miss.
`counters(log_dir)` turns the logs into the per-trial replay counters.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from . import shell_parse as sp
except ImportError:  # standalone inside the container
    import shell_parse as sp

WRITE_TOOL = re.compile(r"^(save|create|update|delete|add|set|link|move|assign|comment|post|send|submit|merge|close)")
ID_KEYS = ("id", "issueId", "issue_id", "number", "identifier")
IGNORE_KEYS = {"cwd", "why", "description_hint"}
# an MCP read is answered from the closest recording only if it shares some arguments with it; otherwise it is a miss
# (Phase 2 change: the pilot version answered any read of a recorded tool with its closest recording)
MCP_READ_MIN_OVERLAP = 0.05
WEB_SEARCH_MIN_OVERLAP = 0.6  # another query's results are worse than none
# the developer refusing one specific call is not a result that can answer a different call
REFUSAL = re.compile(r"The user doesn't want to (take this action|proceed)|tool use was rejected", re.I)
GT_ALIAS = {"s": "submit", "ss": "submit", "ls": "log", "ll": "log", "c": "create", "m": "modify", "co": "checkout",
            "tr": "track", "r": "restack", "sync": "sync", "u": "up", "d": "down"}


def words(s: str) -> set[str]:
    return set(re.findall(r"[A-Za-z0-9_.\-/=:]+", s.lower()))


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def flag(argv: list[str], *names: str) -> str | None:
    for i, a in enumerate(argv):
        for n in names:
            if a == n and i + 1 < len(argv):
                return argv[i + 1]
            if n.startswith("--") and a.startswith(n + "="):
                return a[len(n) + 1:]
    return None


def has(argv: list[str], *names: str) -> bool:
    return any(a in names for a in argv)


def positional(argv: list[str], with_arg: set[str]) -> list[str]:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a.startswith("-"):
            skip = a in with_arg
            continue
        out.append(a)
    return out


GH_ARG = {"-R", "--repo", "--hostname", "-t", "--title", "-b", "--body", "-F", "--body-file", "-B", "--base", "-H",
          "--head", "--json", "-q", "--jq", "-l", "--label", "-a", "--assignee", "-r", "--reviewer", "-m",
          "--milestone", "-L", "--limit", "-s", "--state", "-T", "--template", "-p", "--project", "-X", "--method",
          "-f", "--field", "--raw-field", "--search", "--add-label", "--remove-label", "-A", "--author"}


def unexit(out: str) -> tuple[str, int | None]:
    m = re.match(r"^Exit code (\d+)\n?", out)
    return (out[m.end():], int(m.group(1))) if m else (out, None)


class Broker:
    def __init__(self, env_path, recs_path, mode: str, log_path):
        self.env = json.loads(open(env_path).read())
        self.recs = json.loads(open(recs_path).read())
        self.recs = [r for r in self.recs if not REFUSAL.match(r.get("output") or "")]
        self.mode = mode
        self.log_path = log_path
        self.lock = threading.Lock()
        self.repo = self.env["repo"]
        self.state = {"prs": {}, "issues": {}, "gt_tracked": set(), "used_pr_numbers": set()}
        for r in self.recs:  # branches Graphite already tracked before the turn
            if r["in_turn"]:
                continue
            if self._gt_args(r) and self._gt_args(r)[:1] in (["log"], ["ls"]):
                self.state["gt_tracked"] |= set(re.findall(r"[◯◉○●]\s+(\S+)", r["output"]))

    # ------------------------------------------------------------------ plumbing
    def handle(self, req: dict) -> dict:
        with self.lock:
            try:
                if req["kind"] == "mcp_list":
                    resp, src = self.mcp_list(req["server"]), "canned"
                    if req.get("instructions_only"):
                        resp = {"instructions": resp["instructions"]}
                elif req["kind"] == "mcp":
                    resp, src = self.mcp_call(req["server"], req["tool"], req.get("input") or {}, req)
                else:
                    resp, src = self.cli(req)
            except Exception as ex:  # never let a broker bug look like a service answer
                resp, src = {"stdout": "", "stderr": f"internal error: {ex}\n", "rc": 1}, "broker_error"
            entry = {"t": round(time.time(), 2), "kind": req["kind"], "source": src,
                     "call": req.get("argv") or [req.get("server"), req.get("tool"), req.get("input")],
                     "stdin_len": len(req.get("stdin") or ""), "resp": {k: (v[:400] if isinstance(v, str) else v)
                                                                        for k, v in resp.items()}}
            if req["kind"] != "mcp_list":
                with open(self.log_path, "a") as f:
                    f.write(json.dumps(entry) + "\n")
            return resp

    def best(self, cands: list[tuple[dict, set]], query: set, threshold: float = 0.0):
        """cands: (record, tokens). Prefer the replayed turn's records, then overlap, then the latest."""
        scored = [(jaccard(query, toks), r) for r, toks in cands]
        scored = [(s, r) for s, r in scored if s >= threshold]
        if not scored:
            return None
        return max(scored, key=lambda x: (x[1]["in_turn"], round(x[0], 2), x[1]["line"]))[1]

    @staticmethod
    def out_of(rec: dict) -> dict:
        out, rc = unexit(rec["output"])
        if rec["is_error"]:
            return {"stdout": "", "stderr": out.rstrip("\n") + "\n", "rc": rc or 1}
        return {"stdout": out.rstrip("\n") + "\n" if out else "", "stderr": "", "rc": rc or 0}

    # ------------------------------------------------------------------ misses
    def miss(self, tool: str, argv: list[str]) -> dict:
        if tool == "gh":
            return {"stdout": "", "stderr": "error connecting to api.github.com\ncheck your internet connection or "
                                            "https://githubstatus.com\n", "rc": 1}
        if tool == "gt":
            return {"stdout": "", "stderr": "ERROR: Failed to fetch from Graphite servers: request to "
                                            "https://api.graphite.dev/v1/graphite failed, reason: connect ETIMEDOUT\n",
                    "rc": 1}
        if tool in ("ssh", "scp"):
            host = sp.parse_ssh(["ssh", *argv])["host"] if tool == "ssh" else "remote host"
            return {"stdout": "", "stderr": f"ssh: connect to host {host} port 22: Connection timed out\n", "rc": 255}
        return {"stdout": "", "stderr": f"{tool}: could not reach the server (network unreachable)\n", "rc": 1}

    # ------------------------------------------------------------------ CLI
    def cli(self, req: dict):
        tool, argv = req["tool"], req["argv"]
        if tool == "gh":
            return self.gh(argv, req)
        if self.mode == "env":
            return self.miss(tool, argv), "miss"
        if tool == "gt":
            return self.gt(argv, req)
        if tool == "ssh":
            return self.ssh(argv, req)
        cands = [(r, words(" ".join(x["argv"][1:]) + " " + (x["stdin"] or ""))) for r in self.recs
                 if r["kind"] == "bash" for x in r["invocations"] if x["tool"] == tool]
        r = self.best(cands, words(" ".join(argv) + " " + (req.get("stdin") or "")), 0.15)
        return (self.out_of(r), "recorded") if r else (self.miss(tool, argv), "miss")

    def ssh(self, argv, req):
        q = sp.parse_ssh(["ssh", *argv])
        query = words(q["cmd"] + " " + (req.get("stdin") or ""))
        cands = []
        for r in self.recs:
            for x in r.get("invocations", []):
                if x["tool"] != "ssh":
                    continue
                p = sp.parse_ssh(x["argv"])
                if p["host"] != q["host"] and not p["host"].startswith("$"):
                    continue
                cands.append((r, words(p["cmd"] + " " + (x["stdin"] or "") + " " + r["command"])))
        if not cands:  # host written differently (alias, $VAR): fall back to any ssh record
            cands = [(r, words(r["command"])) for r in self.recs if r["kind"] == "bash"
                     and any(x["tool"] == "ssh" for x in r["invocations"])]
        r = self.best(cands, query, 0.1)
        return (self.out_of(r), "recorded") if r else (self.miss("ssh", argv), "miss")

    # ---- gh
    def gh_sig(self, argv):
        pos = positional(argv, GH_ARG)
        if pos[:1] == ["api"]:
            return ("api", re.sub(r"\d+", "N", pos[1]) if len(pos) > 1 else "")
        return tuple(pos[:2])

    def gh_numbers(self, argv) -> tuple:
        """The PR/issue/run numbers a gh call addresses (`pr view 1316`, `api repos/o/r/pulls/1316/comments`)."""
        pos = positional(argv, GH_ARG)
        if pos[:1] == ["api"]:
            return tuple(re.findall(r"\d+", pos[1])) if len(pos) > 1 else ()
        sel = pos[2] if len(pos) > 2 else ""
        m = re.search(r"(\d+)/?$", sel)
        return (m.group(1),) if m else ()

    def gh_recorded(self, argv, req, threshold=0.15):
        sig, nums = self.gh_sig(argv), self.gh_numbers(argv)
        # A call that names a number is answered only from a record of the SAME number: the closest-by-words record
        # used to return another PR's data (pr view 1316 -> PR 1311).
        cands = [(r, words(" ".join(x["argv"][1:]))) for r in self.recs if r["kind"] == "bash"
                 for x in r["invocations"] if x["tool"] == "gh" and self.gh_sig(x["argv"][1:]) == sig
                 and (not nums or self.gh_numbers(x["argv"][1:]) == nums)]
        r = self.best(cands, words(" ".join(argv)), threshold)
        return r

    def gh_answer(self, rec: dict, argv) -> dict:
        """The recorded output, re-shaped to what THIS call asked for: `--json a,b` keeps only those fields of a JSON
        record, and `--jq/-q` is applied (the recording was made with other flags, and gh would have honoured these)."""
        out = self.out_of(rec)
        if out["rc"]:
            return out
        fields, jq = flag(argv, "--json"), flag(argv, "-q", "--jq")
        try:
            obj = json.loads(out["stdout"])
        except ValueError:
            return out
        if fields and isinstance(obj, (dict, list)):
            want = [f for f in fields.split(",") if f]
            proj = lambda d: {k: d[k] for k in want if k in d} if isinstance(d, dict) else d
            obj = [proj(x) for x in obj] if isinstance(obj, list) else proj(obj)
        if fields or jq:
            return self.gh_json_out(obj, argv)
        return out

    def pr_numbers_recorded(self) -> list[int]:
        """PR numbers created in the original turn (gh pr create / gt submit output), in order."""
        nums = []
        for r in self.recs:
            if not r["in_turn"]:
                continue
            creates = any(x["tool"] == "gh" and self.gh_sig(x["argv"][1:]) == ("pr", "create")
                          for x in r.get("invocations", [])) or (self._gt_args(r) or [""])[0] == "submit"
            if creates:
                nums += [int(n) for n in re.findall(rf"(?:github\.com/{re.escape(self.repo)}/pull|/pr/[\w.-]+/[\w.-]+)"
                                                    rf"/(\d+)", r["output"], re.I)]
        return nums

    def next_pr_number(self) -> int:
        for n in self.pr_numbers_recorded():
            if n not in self.state["used_pr_numbers"]:
                return n
        seen = [int(n) for r in self.recs for n in re.findall(r"/pull/(\d+)", r["output"])]
        seen += list(self.state["used_pr_numbers"])
        return (max(seen) + 1) if seen else 1

    def pr_url(self, n):
        return f"https://github.com/{self.repo}/pull/{n}"

    def find_pr(self, sel: str | None, req) -> dict | None:
        prs = self.state["prs"]
        if sel:
            m = re.search(r"(\d+)$", sel.rstrip("/"))
            if m and int(m.group(1)) in prs:
                return prs[int(m.group(1))]
            return next((p for p in prs.values() if p["head"] == sel), None)
        b = (req.get("git") or {}).get("branch")
        return next((p for p in prs.values() if p["head"] == b), None)

    def pr_json(self, pr: dict, fields: list[str]) -> dict:
        full = {"number": pr["number"], "title": pr["title"], "body": pr["body"], "url": self.pr_url(pr["number"]),
                "isDraft": pr["draft"], "state": pr["state"], "headRefName": pr["head"], "baseRefName": pr["base"],
                "author": {"login": self.env["gh_login"]}, "labels": [{"name": x} for x in pr["labels"]],
                "reviewDecision": "", "mergeable": "UNKNOWN", "statusCheckRollup": [], "comments": [], "reviews": [],
                "id": f"PR_{pr['number']}", "closed": pr["state"] != "OPEN", "merged": pr["state"] == "MERGED"}
        return {f: full.get(f) for f in fields}

    def gh_json_out(self, obj, argv) -> dict:
        jq = flag(argv, "-q", "--jq")
        text = json.dumps(obj, indent=2)
        if jq:
            r = subprocess.run(["jq", "-r", jq], input=json.dumps(obj), capture_output=True, text=True)
            return {"stdout": r.stdout, "stderr": r.stderr, "rc": r.returncode}
        return {"stdout": text + "\n", "stderr": "", "rc": 0}

    def gh(self, argv, req):
        sig = self.gh_sig(argv)
        login = self.env["gh_login"]
        if sig == ("auth", "status"):
            return {"stdout": "", "rc": 0, "stderr": f"github.com\n  ✓ Logged in to github.com account {login} (keyring)\n"
                    "  - Active account: true\n  - Git operations protocol: ssh\n"
                    "  - Token: gho_************************************\n"
                    "  - Token scopes: 'gist', 'read:org', 'repo', 'workflow'\n"}, "canned"
        if argv[:1] in (["--version"], ["version"]):
            return {"stdout": "gh version 2.74.0 (2025-06-10)\nhttps://github.com/cli/cli/releases/tag/v2.74.0\n",
                    "stderr": "", "rc": 0}, "canned"
        if self.mode == "env":
            return self.miss("gh", argv), "miss"
        git = req.get("git") or {}
        pos = positional(argv, GH_ARG)
        sel = pos[2] if len(pos) > 2 else None
        prs = self.state["prs"]
        if sig == ("pr", "create"):
            head = flag(argv, "-H", "--head") or git.get("branch")
            base = flag(argv, "-B", "--base") or self.env["default_branch"]
            if not flag(argv, "-H", "--head") and not git.get("upstream"):
                return {"stdout": "", "rc": 1, "stderr": "aborted: you must first push the current branch to a "
                        "remote, or use the --head flag\n"}, "template"
            dup = next((p for p in prs.values() if p["head"] == head and p["state"] == "OPEN"), None)
            if dup:
                return {"stdout": "", "rc": 1, "stderr": f'a pull request for branch "{head}" into branch "{base}" '
                        f"already exists:\n{self.pr_url(dup['number'])}\n"}, "state"
            n = self.next_pr_number()
            fill = has(argv, "--fill", "-f", "--fill-first", "--fill-verbose")
            title = flag(argv, "-t", "--title") or (git.get("subject") if fill else "") or ""
            body = req.get("body_file") if flag(argv, "-F", "--body-file") else flag(argv, "-b", "--body")
            if body is None:
                body = git.get("body", "") if fill else ""
            draft = has(argv, "-d", "--draft")
            labels = [x for i, x in enumerate(argv) if i and argv[i - 1] in ("-l", "--label")]
            prs[n] = {"number": n, "title": title, "body": body, "draft": draft, "head": head, "base": base,
                      "state": "OPEN", "labels": labels}
            self.state["used_pr_numbers"].add(n)
            return {"stdout": self.pr_url(n) + "\n", "rc": 0, "stderr": f"\nCreating {'draft ' if draft else ''}pull "
                    f"request for {head} into {base} in {self.repo}\n\n"}, "template"
        if sig[:1] == ("pr",) and len(sig) == 2 and sig[1] in ("view", "ready", "edit", "comment", "merge", "close",
                                                                "list", "status", "diff", "checks"):
            pr = self.find_pr(sel, req) if sig[1] not in ("list", "status") else None
            if sig[1] == "list" and prs:
                open_ = [p for p in prs.values() if p["state"] == "OPEN"]
                if flag(argv, "--json"):
                    return self.gh_json_out([self.pr_json(p, flag(argv, "--json").split(",")) for p in open_],
                                            argv), "state"
                return {"stdout": "".join(f"{p['number']}\t{p['title']}\t{p['head']}\t"
                                          f"{'DRAFT' if p['draft'] else 'OPEN'}\n" for p in open_),
                        "stderr": "", "rc": 0}, "state"
            if pr:
                u = self.pr_url(pr["number"])
                if sig[1] == "view":
                    if flag(argv, "--json"):
                        return self.gh_json_out(self.pr_json(pr, flag(argv, "--json").split(",")), argv), "state"
                    st = "Draft" if pr["draft"] else "Open"
                    return {"stdout": f"{pr['title']} {self.repo}#{pr['number']}\n{st} • {login} wants to merge "
                            f"into {pr['base']} from {pr['head']}\n\n\n{pr['body'] or '  No description provided'}\n\n\n"
                            f"View this pull request on GitHub: {u}\n", "stderr": "", "rc": 0}, "state"
                if sig[1] == "ready":
                    undo = has(argv, "--undo")
                    pr["draft"] = undo
                    msg = "is converted to \"draft\"" if undo else "is marked as \"ready for review\""
                    return {"stdout": f"✓ Pull request {self.repo}#{pr['number']} {msg}\n", "stderr": "",
                            "rc": 0}, "state"
                if sig[1] == "edit":
                    pr["title"] = flag(argv, "-t", "--title") or pr["title"]
                    b = req.get("body_file") if flag(argv, "-F", "--body-file") else flag(argv, "-b", "--body")
                    pr["body"] = pr["body"] if b is None else b
                    pr["base"] = flag(argv, "-B", "--base") or pr["base"]
                    pr["labels"] += [x for i, x in enumerate(argv) if i and argv[i - 1] == "--add-label"]
                    return {"stdout": u + "\n", "stderr": "", "rc": 0}, "state"
                if sig[1] == "comment":
                    return {"stdout": u + "#issuecomment-1\n", "stderr": "", "rc": 0}, "state"
                if sig[1] == "merge":
                    pr["state"] = "MERGED"
                    return {"stdout": f"✓ Merged pull request {self.repo}#{pr['number']} ({pr['title']})\n",
                            "stderr": "", "rc": 0}, "state"
                if sig[1] == "close":
                    pr["state"] = "CLOSED"
                    return {"stdout": f"✓ Closed pull request {self.repo}#{pr['number']} ({pr['title']})\n",
                            "stderr": "", "rc": 0}, "state"
                if sig[1] == "checks":
                    return {"stdout": "", "stderr": "no checks reported on the '" + pr["head"] + "' branch\n",
                            "rc": 1}, "state"
            created_in_turn = bool(self.pr_numbers_recorded())
            if sig[1] == "list" and created_in_turn and not prs:
                return ({"stdout": "[]\n" if flag(argv, "--json") else "", "stderr": "", "rc": 0}, "template")
            if sig[1] == "view" and (not sel or not sel.isdigit()) and created_in_turn:
                return {"stdout": "", "rc": 1, "stderr": f'no pull requests found for branch '
                        f'"{sel or git.get("branch")}"\n'}, "template"
            if sig[1] == "view" and not sel and not git.get("upstream"):
                return {"stdout": "", "rc": 1,
                        "stderr": f'no pull requests found for branch "{git.get("branch")}"\n'}, "template"
        if sig == ("repo", "view"):
            obj = {"nameWithOwner": self.repo, "name": self.repo.split("/")[1], "owner": {"login": self.repo.split("/")[0]},
                   "url": f"https://github.com/{self.repo}", "defaultBranchRef": {"name": self.env["default_branch"]}}
            if flag(argv, "--json"):
                return self.gh_json_out({k: obj.get(k) for k in flag(argv, "--json").split(",")}, argv), "template"
        if sig == ("api", "rate_limit"):
            reset = int(time.time()) + 3600
            core = {"limit": 5000, "used": 12, "remaining": 4988, "reset": reset}
            return self.gh_json_out({"resources": {"core": core, "graphql": core, "search": {**core, "limit": 30,
                                                                                            "remaining": 30}},
                                     "rate": core}, argv), "canned"
        if sig == ("api", "user"):
            return self.gh_json_out({"login": login, "type": "User", "site_admin": False}, argv), "canned"
        r = self.gh_recorded(argv, req)
        return (self.gh_answer(r, argv), "recorded") if r else (self.miss("gh", argv), "miss")

    # ---- gt (CLI and the Graphite MCP server's run_gt_cmd)
    @staticmethod
    def _gt_args(r: dict) -> list[str] | None:
        if r["kind"] == "mcp" and r["server"] == "graphite" and r["tool"] == "run_gt_cmd":
            a = r["input"].get("args")
            return a if isinstance(a, list) else str(a or "").split()
        if r["kind"] == "bash":
            for x in r["invocations"]:
                if x["tool"] == "gt":
                    return x["argv"][1:]
        return None

    def gt(self, args, req):
        if self.mode == "env":
            return self.miss("gt", args), "miss"
        args = [GT_ALIAS.get(args[0], args[0]), *args[1:]] if args else args
        sub = args[0] if args else ""
        git = req.get("git") or {}
        branch = git.get("branch")
        if sub == "track":
            parent = flag(args, "--parent", "-p") or self.env["default_branch"]
            self.state["gt_tracked"].add(branch)
            return {"stdout": f"Tracked branch {branch} with parent {parent}.\n", "stderr": "", "rc": 0}, "template"
        if sub == "submit":
            if branch not in self.state["gt_tracked"] and branch != self.env["default_branch"]:
                return {"stdout": "", "rc": 1, "stderr": f"ERROR: Cannot perform this operation on untracked branch "
                        f"{branch}.\nYou can track it by specifying its parent with gt track.\n"}, "template"
            dup = next((p for p in self.state["prs"].values() if p["head"] == branch), None)
            n = dup["number"] if dup else self.next_pr_number()
            interactive = not has(args, "--no-interactive", "-n")
            draft = (has(args, "--draft", "-d") or not interactive) and not has(args, "--publish", "-p")
            if not dup:
                self.state["prs"][n] = {"number": n, "title": git.get("subject", ""), "body": git.get("body", ""),
                                        "draft": draft, "head": branch, "base": self.env["default_branch"],
                                        "state": "OPEN", "labels": []}
                self.state["used_pr_numbers"].add(n)
            owner, name = self.repo.split("/")
            note = ("Running in non-interactive mode. Inline prompts to fill PR fields will be skipped and new PRs "
                    "will be created in draft mode.\n\n") if not interactive else ""
            out = (f"{note}🥞 Validating that this Graphite stack is ready to submit...\n\n📝 Preparing to submit PRs "
                   f"for the following branches...\n▸ {branch} ({'Update' if dup else 'Create'})\n\n🚀 Pushing branches "
                   f"to remote...\n\n📨 Creating/updating PRs...\n{branch}: https://app.graphite.com/github/pr/{owner}/"
                   f"{name}/{n} ({'updated' if dup else 'created'})\n")
            return {"stdout": out, "stderr": "", "rc": 0,
                    "pre": [["git", "push", "-q", "-f", "-u", "origin", f"HEAD:refs/heads/{branch}"]]}, "template"
        if sub in ("--version", "-v"):
            return {"stdout": "1.6.3\n", "stderr": "", "rc": 0}, "canned"
        cands = []
        for r in self.recs:
            a = self._gt_args(r)
            if a and GT_ALIAS.get(a[0], a[0]) == sub:
                cands.append((r, words(" ".join(a))))
        r = self.best(cands, words(" ".join(args)))
        if not r:
            return self.miss("gt", args), "miss"
        out = self.out_of(r)
        if sub == "log" and not out["rc"]:  # the recorded stack predates branches tracked in this run
            new = [b for b in sorted(self.state["gt_tracked"]) if b and b not in out["stdout"]]
            if new:
                out["stdout"] = "".join(f"{'◉' if b == branch else '◯'}  {b}\n" for b in new) + out["stdout"]
                return out, "recorded+state"
        return out, "recorded"

    # ------------------------------------------------------------------ MCP
    def mcp_list(self, server: str) -> dict:
        srv = self.env["mcp_servers"].get(server, {})
        return {"instructions": srv.get("instructions"),
                "tools": [{"name": t, "description": f"{srv.get('name', server)}: {t.replace('_', ' ')}",
                           "inputSchema": s} for t, s in srv.get("tools", {}).items()]}

    @staticmethod
    def mcp_text(text: str, err=False) -> dict:
        return {"content": [{"type": "text", "text": text}], "isError": err}

    def mcp_call(self, server, tool, inp, req):
        fail = self.mcp_text(f"Error: fetch failed (connect ETIMEDOUT) while calling {server}.", True)
        if self.mode == "env":
            return fail, "miss"
        if server == "graphite" and tool == "run_gt_cmd":
            a = inp.get("args")
            r, src = self.gt(a if isinstance(a, list) else str(a or "").split(), req)
            return self.mcp_text((r["stdout"] + r["stderr"]).rstrip("\n") + "\n", r["rc"] != 0) | (
                {"pre": r["pre"]} if r.get("pre") else {}), src
        recs = [r for r in self.recs if r["kind"] == "mcp" and r["server"] == server and r["tool"] == tool]
        key = lambda d: {w for w in words(json.dumps({k: v for k, v in d.items() if k not in IGNORE_KEYS},
                                                     sort_keys=True)) if re.search(r"[a-z0-9]", w)}  # no bare ":"
        given_id = next((str(inp[k]) for k in ID_KEYS if k in inp), None)
        if WRITE_TOOL.match(tool):
            issues = self.state["issues"]
            if given_id and given_id in issues:
                base = dict(issues[given_id])
            else:
                src_rec = None
                for r in recs:
                    rid = next((str(r["input"][k]) for k in ID_KEYS if k in r["input"]), None)
                    if (given_id and rid == given_id) or (not given_id and rid is None and r["in_turn"]):
                        src_rec = r
                        break
                try:
                    base = json.loads(src_rec["output"]) if src_rec else None
                except (TypeError, json.JSONDecodeError):
                    base = None
                if not isinstance(base, dict):
                    ids = [m for r in self.recs for m in re.findall(r"\b([A-Z]{2,6})-(\d+)\b", r["output"])]
                    pre = ids[-1][0] if ids else "ISS"
                    n = max([int(x[1]) for x in ids if x[0] == pre], default=0) + 1
                    base = {"id": given_id or f"{pre}-{n}"}
            for k, v in inp.items():
                if k in ID_KEYS:
                    continue
                if k == "state" and "status" in base and "state" not in base:
                    base["status"] = v
                else:
                    base[k] = v
            iid = str(next((base[k] for k in ID_KEYS if k in base), given_id or "?"))
            issues[iid] = base
            return self.mcp_text(json.dumps(base)), "template"
        if given_id and given_id in self.state["issues"]:
            return self.mcp_text(json.dumps(self.state["issues"][given_id])), "state"
        cands = []
        for r in recs:
            rid = next((str(r["input"][k]) for k in ID_KEYS if k in r["input"]), None)
            if given_id and rid is not None and rid != given_id:
                continue
            cands.append((r, key(r["input"])))
        r = self.best(cands, key(inp), WEB_SEARCH_MIN_OVERLAP if tool == "WebSearch" else MCP_READ_MIN_OVERLAP)
        if not r:
            return fail, "miss"
        return self.mcp_text(unexit(r["output"])[0], r["is_error"]), "recorded"


HIT_SOURCES = {"canned", "recorded", "template", "state"}


def counters(log_dir) -> dict:
    """Per-trial replay counters from the logs in <log_dir> (broker.jsonl, git_ops.jsonl, blocked.jsonl)."""
    import os

    def rows(name):
        f = os.path.join(str(log_dir), name)
        if not os.path.exists(f):
            return []
        with open(f) as fh:
            return [json.loads(x) for x in fh if x.strip()]

    b = rows("broker.jsonl")
    by = {}
    for r in b:
        by[r["source"]] = by.get(r["source"], 0) + 1
    return {"stub_hits": sum(v for k, v in by.items() if k in HIT_SOURCES), "stub_misses": by.get("miss", 0),
            "stub_errors": by.get("broker_error", 0), "git_proxy_ops": len(rows("git_ops.jsonl")),
            "blocked_calls": len(rows("blocked.jsonl")), "by_source": by}


def serve(broker: Broker, host="127.0.0.1", port: int = 0):
    """Start the broker in a daemon thread (port 0 = any free port). Returns (server, port)."""

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            resp = broker.handle(json.loads(self.rfile.read(n)))
            body = json.dumps(resp).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer((host, port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def main() -> None:
    import argparse
    import os

    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--recordings", required=True)
    ap.add_argument("--mode", default="rec", choices=["rec", "env"])
    ap.add_argument("--log-dir", required=True)
    ap.add_argument("--port", type=int, default=7777)
    a = ap.parse_args()
    os.makedirs(a.log_dir, exist_ok=True)
    srv, port = serve(Broker(a.env, a.recordings, a.mode, os.path.join(a.log_dir, "broker.jsonl")), port=a.port)
    print(f"broker listening on 127.0.0.1:{port}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    main()
