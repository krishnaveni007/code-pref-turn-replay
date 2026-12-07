"""Phase 0: static replayability audit of all 329 points (no model calls).

For each point we scan the tool calls of its session in two windows:
  in_turn  the original agent turn being replayed (after the replay message, before the next human message /
           the correction). This is what the replayed agent will most likely try again.
  history  everything earlier in the session (already in the restored conversation; matters for environment state).

Categories (regex/heuristic over tool names, Bash commands and file paths):
  git_remote  git push/pull/fetch/clone/ls-remote, gh/gt/glab, PR/issue API tools
  mcp         mcp__* tools (browser-automation MCPs are split out as `browser`)
  browser     claude-in-chrome / playwright / Claude_Browser / computer-use
  web         WebFetch / WebSearch / curl|wget to http(s)
  pkg_install network package installs (npm/pnpm/yarn/bun add|install, npx, pip/uv/poetry/cargo/go get, brew, apt)
  remote_exec ssh/scp/rsync and cloud CLIs (aws, gcloud, kubectl, vercel, supabase, wrangler, fly, ...)
  docker      docker / docker compose / podman
  localhost   calls to localhost services (dev server, DB) that must be running
  abs_outside Read/Edit of absolute paths outside the session's repo root (excl. /tmp); Write is fine
  claude_home Read/Edit under ~/.claude (user skills, rules, memory) except plans/ and persisted tool-results/
  env_cred    env/credential reads (printenv, .env files, *_KEY/TOKEN vars, ~/.aws, keychain)
  user_skill  Skill calls (user-level skills may not exist in the container)

Class (in-turn evidence decides; history only adds flags):
  blocked       in-turn browser automation or docker, or no anchor in conversations.parquet
  fixable_stub  in-turn mcp / web / remote_exec / pkg_install / localhost / abs_outside / env_cred / user_skill
  fixable_git   in-turn git_remote only
  clean         none of the above in-turn
"""

from __future__ import annotations

import collections as C
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import REPORTS, anchor, human_messages, load_conv, load_points  # noqa: E402

RX = {
    "git_remote": re.compile(
        r"\bgit\s+(?:-C\s+\S+\s+)?(?:push|pull|fetch|clone|ls-remote|remote\s+update|submodule\s+update)\b"
        r"|(?:^|[\s;&|(`])(?:gh|gt|glab|hub)\s+[a-z]"
    ),
    "web": re.compile(r"\b(?:curl|wget|http|https)\b[^\n]*https?://(?!localhost|127\.0\.0\.1|0\.0\.0\.0)"),
    "localhost": re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0):\d+|\b(?:psql|redis-cli|mysql|mongosh)\b"),
    "pkg_install": re.compile(
        r"\b(?:npm|pnpm|yarn|bun)\s+(?:i|install|add|ci|update|upgrade|dlx)\b|\b(?:npx|bunx|uvx|pipx)\s"
        r"|\bpip3?\s+install\b|\buv\s+(?:add|sync|pip\s+install|lock|tool\s+install)\b|\bpoetry\s+(?:install|add)\b"
        r"|\bcargo\s+(?:add|install|update|fetch)\b|\bgo\s+(?:get|mod\s+download|install)\b|\bbrew\s+install\b"
        r"|\bapt(?:-get)?\s+install\b|\bgem\s+install\b|\bbundle\s+install\b"
    ),
    "remote_exec": re.compile(
        r"(?:^|[\s;&|(`])(?:ssh|scp|rsync|kubectl|aws|gcloud|gsutil|az|vercel|fly|flyctl|wrangler|firebase|supabase"
        r"|heroku|railway|netlify|terraform|modal|doppler|stripe|sentry-cli|convex)\s"
    ),
    "docker": re.compile(r"(?:^|[\s;&|(`])(?:docker|docker-compose|podman)\s"),
    "env_cred": re.compile(
        r"\bprintenv\b|(?:^|[\s;&|])env\s*(?:$|\|)|\$\{?[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)\b|(?:^|[\s/])\.env(?:\.\w+)?\b"
        r"|~/\.aws|\bsecurity\s+find-|\bop\s+read\b|\bgh\s+auth\b"
    ),
}
BROWSER_MCP = re.compile(r"claude-in-chrome|playwright|Claude_Browser|computer-use|puppeteer|browser", re.I)
PR_TOOLS = re.compile(r"^_(?:create_pull_request|add_comment_to_issue|list_pull_request|get_pr|label_pr|reply_to_review|resolve_review)")
FILE_TOOLS = {"Read", "Edit", "MultiEdit", "NotebookEdit", "read", "edit"}  # need the file to exist; Write does not
CMD_TOOLS = {"Bash", "bash", "exec_command", "exec", "shell", "PowerShell", "Monitor"}


def strip_heredocs(c: str) -> str:
    """Drop heredoc bodies (file contents written via cat <<EOF), which are not commands."""
    out, term = [], None
    for line in c.split("\n"):
        if term is not None:
            if line.strip() == term:
                term = None
            continue
        out.append(line)
        m = re.search(r"<<-?\s*['\"]?(\w+)['\"]?", line)
        if m:
            term = m.group(1)
    return "\n".join(out)


def cmd_text(r) -> str:
    if isinstance(r.command, str) and r.command:
        return strip_heredocs(r.command)
    try:
        j = json.loads(r.tool_input_json) if isinstance(r.tool_input_json, str) else {}
    except Exception:
        return ""
    v = j.get("cmd") or j.get("command") or ""
    return strip_heredocs(" ".join(v) if isinstance(v, list) else str(v))


def repo_root(paths: list[str], repo_id: str) -> str | None:
    """Guess the session's repo root from absolute file paths: the deepest directory named like the repo, else the
    most common 3–5 component prefix."""
    name = repo_id.split("/")[-1].lower()
    cands = C.Counter()
    for p in paths:
        parts = p.split("/")
        for i in range(1, len(parts) - 1):  # shallowest directory named like the repo (worktrees: name-*)
            if parts[i].lower() == name or parts[i].lower().startswith(name):
                cands["/".join(parts[: i + 1])] += 1
                break
    if cands:
        return cands.most_common(1)[0][0]
    pre = C.Counter()
    for p in paths:
        parts = p.split("/")
        for d in (4, 5):
            if len(parts) > d:
                pre["/".join(parts[:d])] += 1
    return pre.most_common(1)[0][0] if pre else None


def classify_rows(rows: pd.DataFrame, root: str | None) -> tuple[C.Counter, dict]:
    cnt, ex = C.Counter(), {}
    for r in rows.itertuples():
        name = r.tool_name or ""
        hits = []
        if name.startswith("mcp__"):
            hits.append("browser" if BROWSER_MCP.search(name) else "mcp")
        elif name in ("WebFetch", "WebSearch", "web_search", "web_fetch", "webfetch"):
            hits.append("web")
        elif PR_TOOLS.match(name):
            hits.append("git_remote")
        elif name == "Skill":
            hits.append("user_skill")
        if name in CMD_TOOLS or (isinstance(r.command, str) and r.command):
            c = cmd_text(r)
            for k, rx in RX.items():
                if rx.search(c):
                    hits.append(k)
        if name in FILE_TOOLS and isinstance(r.file_path, str) and r.file_path.startswith("/") and root:
            fp = r.file_path
            under = fp.startswith(root) or fp.startswith(("/tmp", "/private/tmp", "/var/folders"))
            if not under:
                # Claude Code's own files (plans, persisted tool results) are recreated or restorable from the transcript
                if "/.claude/" in fp:
                    if not re.search(r"/\.claude/(plans|projects/[^/]+/[^/]+/tool-results)/", fp):
                        hits.append("claude_home")
                else:
                    hits.append("abs_outside")
            if re.search(r"/\.env(\.|$)|credentials|\.aws/|\.ssh/", fp):
                hits.append("env_cred")
        for h in set(hits):
            cnt[h] += 1
            ex.setdefault(h, (name + ": " + (cmd_text(r) or str(r.file_path) or ""))[:160].replace("\n", " "))
    return cnt, ex


ORDER = ["blocked", "fixable_stub", "fixable_git", "clean"]
STUB = {"mcp", "web", "remote_exec", "pkg_install", "localhost", "abs_outside", "claude_home", "env_cred", "user_skill"}


def main() -> None:
    conv = load_conv(
        ["session_id", "turn_number", "role", "turn_type", "content", "timestamp", "source_entry_uuid", "tool_name",
         "command", "file_path", "tool_input_json"]
    )
    by = {s: d for s, d in conv.groupby("session_id")}
    out = []
    for p in load_points():
        d = by.get(p["session_id"])
        a = anchor(p, human_messages(d)) if d is not None else {"status": "no_session"}
        row = dict(point_id=p["point_id"], user_id=p["user_id"], agent=p["agent"], trigger=p["trigger"],
                   repo_id=p["repo_id"], reconstruction_status=p["reconstruction_status"], anchor=a["status"])
        if "turn_start_row" not in a:
            row.update(cls="blocked", reasons="no_anchor")
            out.append(row)
            continue
        tu = d[d.role == "tool_use"]
        fps = [x for x in tu.file_path.dropna() if isinstance(x, str) and x.startswith("/")]
        root = repo_root(fps, p["repo_id"])
        win = tu[(tu.turn_number >= a["turn_start_row"]) & (tu.turn_number < a["window_end_row"])]
        his = tu[tu.turn_number < a["turn_start_row"]]
        ci, exi = classify_rows(win, root)
        ch, _ = classify_rows(his, root)
        cats = set(ci)
        if "browser" in cats or "docker" in cats:
            cls, reasons = "blocked", sorted(cats & {"browser", "docker"})
        elif cats & STUB:
            cls, reasons = "fixable_stub", sorted(cats & STUB)
        elif "git_remote" in cats:
            cls, reasons = "fixable_git", ["git_remote"]
        else:
            cls, reasons = "clean", []
        row.update(
            cls=cls, reasons=";".join(reasons), repo_root_guess=root, n_tool_calls_in_turn=len(win),
            **{f"in_{k}": ci.get(k, 0) for k in ["git_remote", "mcp", "browser", "web", "pkg_install", "remote_exec", "docker", "localhost", "abs_outside", "claude_home", "env_cred", "user_skill"]},
            **{f"hist_{k}": ch.get(k, 0) for k in ["git_remote", "mcp", "browser", "web", "pkg_install", "remote_exec", "docker", "abs_outside"]},
            mcp_servers_in_turn=";".join(sorted({n.split("__")[1] for n in win.tool_name.dropna() if n.startswith("mcp__")})),
            examples=" || ".join(f"{k}={v}" for k, v in sorted(exi.items())),
        )
        out.append(row)
    df = pd.DataFrame(out)
    REPORTS.mkdir(exist_ok=True)
    df.to_csv(REPORTS / "replayability.csv", index=False)
    print(df.groupby(["agent", "cls"]).size().unstack(fill_value=0))
    print(df.groupby(["trigger", "cls"]).size().unstack(fill_value=0))
    pil = df[df.user_id == "Naruto296Mike"]
    print("pilot:", pil.cls.value_counts().to_dict())
    rc = C.Counter(r for x in df.reasons.dropna() for r in x.split(";") if r)
    print("reasons (points):", rc.most_common())
    print("pilot reasons:", C.Counter(r for x in pil.reasons.dropna() for r in x.split(";") if r).most_common())


if __name__ == "__main__":
    main()
