"""Native transcripts as Claude Code session entries, so restore, recordings, tasks and the judge work on every agent.

claude_lines(point) -> Native(lines, context_range, turn_range) with Claude Code JSONL entries (dicts):
  - Claude Code: the pool transcript as is; ranges = the point's context_line_range / turn_line_range.
  - Codex (rollout JSONL; ranges index lines) and OpenCode (session JSON; ranges index `messages`): converted.
    User prompts -> user text entries; assistant text -> assistant text entries; every tool call -> an assistant
    `tool_use` entry followed by a user `tool_result` entry, tools mapped to their Claude Code counterparts
    (Codex exec_command/shell and OpenCode bash -> Bash; apply_patch -> Bash `apply_patch <<'PATCH'` (Codex's own
    form); read/grep/glob/edit/write/task/todowrite/webfetch/websearch -> Read/Grep/Glob/Edit/Write/Task/TodoWrite/
    WebFetch/WebSearch; MCP tools -> mcp__<server>__<tool>; others keep their name). Reasoning, token counts and
    environment/permission preambles are dropped (they are not conversation, and Claude Code thinking blocks need
    signatures). The visible context starts at the last compaction before the turn: Codex `compacted`
    (its replacement_history, then what follows) / OpenCode `compaction` (the summary message, then what follows),
    shown as a Claude Code compact-summary user entry.
Every native index maps to the index of the first converted entry made from it, so the ranges carry over.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tre import config

CODEX_SKIP_USER = ("<environment_context>", "# AGENTS.md instructions", "<user_instructions>", "<permissions",
                   "<turn_aborted>")
NS = uuid.UUID("6f1c2d3e-4b5a-4c6d-8e7f-9a0b1c2d3e4f")


@dataclass
class Native:
    lines: list[dict]  # Claude Code entries; converted ones carry the original cwd (restore rewrites it)
    context_range: tuple[int, int]
    turn_range: tuple[int, int]
    fmt: str


def _id(*parts) -> str:
    return str(uuid.uuid5(NS, "|".join(str(p) for p in parts)))


class _Out:
    def __init__(self, sid: str, cwd: str = ""):
        self.sid, self.rows, self.last, self.cwd = sid, [], None, cwd

    def add(self, typ: str, content, ts: str, **kw) -> None:
        u = _id(self.sid, len(self.rows))
        msg = {"role": typ, "content": content}
        if typ == "assistant":
            msg = {"id": "msg_" + u.replace("-", "")[:24], "type": "message", "role": "assistant",
                   "model": "converted", "content": content, "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 0, "output_tokens": 0}}
        self.rows.append({"parentUuid": self.last, "isSidechain": False, "userType": "external", "cwd": self.cwd,
                          "sessionId": self.sid, "version": "converted", "type": typ, "message": msg, "uuid": u,
                          "timestamp": ts, **kw})
        self.last = u

    def tool(self, name: str, inp: dict, output: str, ts: str, call_id: str, is_error: bool = False) -> None:
        tid = "toolu_" + _id(self.sid, call_id).replace("-", "")[:24]
        self.add("assistant", [{"type": "tool_use", "id": tid, "name": name, "input": inp}], ts)
        self.add("user", [{"type": "tool_result", "tool_use_id": tid, "content": output or "",
                           **({"is_error": True} if is_error else {})}], ts)


def _patch_cmd(patch: str) -> dict:
    return {"command": f"apply_patch <<'PATCH'\n{patch}\nPATCH", "description": "apply_patch"}


def _mcp(name: str) -> str | None:
    if name.startswith("mcp__"):
        return name
    if "__" in name:
        s, t = name.split("__", 1)
        return f"mcp__{s}__{t}"
    return None


# ------------------------------------------------------------------ Codex

def _codex_text(content) -> str:
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and "text" in c)


_CODEX_HEAD = re.compile(r"^Chunk ID: .*?\n(?:Wall time: .*?\n)?(?:Process exited with code (?P<code>-?\d+)\n|"
                        r"Process running with session ID .*?\n)?(?:Original token count: .*?\n)?Output:\n?", re.S)


def _codex_out(raw) -> tuple[str, bool]:
    """Codex tool output -> (text in Claude Code's convention, is_error). exec_command wraps output in a header
    (Chunk ID / Wall time / Process exited with code N / Original token count / Output:); it is removed and a
    non-zero exit becomes Claude Code's leading `Exit code N` line (what the replay broker reads)."""
    if not isinstance(raw, str):
        return json.dumps(raw, ensure_ascii=False), False
    try:
        d = json.loads(raw)
        if isinstance(d, dict) and "output" in d:
            raw = str(d["output"])
    except json.JSONDecodeError:
        pass
    m = _CODEX_HEAD.match(raw)
    if not m:
        return raw, False
    text, code = raw[m.end():], m.group("code")
    if code is not None and int(code) != 0:
        return f"Exit code {code}\n{text}", True
    return text, False


def _codex_tool(name: str, args: dict, namespace: str = "") -> tuple[str, dict]:
    if namespace.startswith("mcp__"):  # e.g. mcp__codex_apps__github + _fetch_issue -> mcp__github__fetch_issue
        server = namespace[len("mcp__"):].replace("codex_apps__", "")
        return f"mcp__{server}__{name.lstrip('_')}", args
    if name == "write_stdin":
        chars = args.get("chars", "")
        return "Bash", {"command": f"# write_stdin to running session {args.get('session_id')}: {chars!r}",
                        "description": "write_stdin"}
    if name == "exec":
        return "Bash", {"command": "# codex exec (JavaScript tool script)\n" + str(args.get("input", "")),
                        "description": "exec"}
    if name == "spawn_agent":
        return "Task", {"description": str(args.get("agent_type", "agent")), "prompt": str(args.get("message", "")),
                        "subagent_type": "general-purpose"}
    if name == "view_image":
        return "Read", {"file_path": args.get("path", "")}
    if name == "request_user_input":
        return "AskUserQuestion", args
    if name in ("exec_command", "shell", "local_shell", "container.exec"):
        cmd = args.get("cmd") or args.get("command") or ""
        if isinstance(cmd, list):
            cmd = " ".join(cmd[2:]) if cmd[:2] in (["bash", "-lc"], ["bash", "-c"], ["zsh", "-lc"]) else " ".join(cmd)
        return "Bash", {"command": cmd, "description": ""}
    if name == "apply_patch":
        return "Bash", _patch_cmd(args.get("input", ""))
    if name == "update_plan":
        return "TodoWrite", {"todos": [{"content": s.get("step", ""), "status": s.get("status", "pending")}
                                       for s in args.get("plan", [])]}
    m = _mcp(name)
    return (m, args) if m else (name, args)


def codex(path: Path, sid: str) -> tuple[list[dict], list[int], list[int]]:
    """-> (entries, first entry index per native line, native lines that are compactions)."""
    out, idx, comps = _Out(sid), [], []
    calls: dict[str, tuple[str, dict, str, str]] = {}
    for i, raw in enumerate(path.read_text().splitlines()):
        idx.append(len(out.rows))
        try:
            e = json.loads(raw)
        except json.JSONDecodeError:
            continue
        ts, pl = e.get("timestamp", ""), e.get("payload") or {}
        t = e.get("type")
        if t in ("session_meta", "turn_context") and isinstance(pl, dict) and pl.get("cwd"):
            out.cwd = pl["cwd"]
        if t == "compacted":
            comps.append(i)
            hist = "\n\n".join(f"{h.get('role', '')}: {_codex_text(h.get('content'))}"
                               for h in pl.get("replacement_history") or [] if h.get("type") == "message")
            text = (pl.get("message") or "") + ("\n\n" + hist if hist else "")
            out.add("user", "This session is being continued from a previous conversation that ran out of context. "
                    "The summary below covers the earlier portion of the conversation.\n\n" + text, ts,
                    isCompactSummary=True)
        elif t == "event_msg" and pl.get("type") == "user_message":
            out.add("user", pl.get("message", ""), ts)
        elif t == "response_item":
            k = pl.get("type")
            if k == "message" and pl.get("role") == "assistant":
                text = _codex_text(pl.get("content"))
                if text.strip():
                    out.add("assistant", [{"type": "text", "text": text}], ts)
            elif k in ("function_call", "custom_tool_call"):
                args = pl.get("arguments")
                try:
                    args = json.loads(args) if isinstance(args, str) else (args or {})
                except json.JSONDecodeError:
                    args = {"raw": args}
                if k == "custom_tool_call":
                    args = {"input": pl.get("input", "")}
                calls[pl.get("call_id")] = (pl.get("name", "tool"), args, ts, pl.get("namespace") or "")
            elif k in ("function_call_output", "custom_tool_call_output"):
                name, args, cts, ns = calls.pop(pl.get("call_id"), ("tool", {}, ts, ""))
                cname, cinp = _codex_tool(name, args, ns)
                text, err = _codex_out(pl.get("output"))
                out.tool(cname, cinp, text, cts, pl.get("call_id") or str(i), is_error=err)
            elif k == "web_search_call":
                a = pl.get("action") or {}
                out.tool("WebSearch", {"query": a.get("query", "")}, "", ts, f"ws{i}")
    idx.append(len(out.rows))
    return out.rows, idx, comps


# ------------------------------------------------------------------ OpenCode

def _ms(t) -> str:
    return datetime.fromtimestamp(t / 1000, UTC).isoformat().replace("+00:00", "Z") if t else ""


def _oc_tool(tool: str, x: dict) -> tuple[str, dict]:
    if tool == "bash":
        return "Bash", {"command": x.get("command", ""), "description": x.get("description", "")}
    if tool == "apply_patch":
        return "Bash", _patch_cmd(x.get("patchText", ""))
    if tool == "read":
        return "Read", {"file_path": x.get("filePath", ""), **{k: x[k] for k in ("offset", "limit") if k in x}}
    if tool == "grep":
        return "Grep", {"pattern": x.get("pattern", ""), **({"path": x["path"]} if "path" in x else {}),
                        **({"glob": x["include"]} if "include" in x else {})}
    if tool == "glob":
        return "Glob", {"pattern": x.get("pattern", ""), **({"path": x["path"]} if "path" in x else {})}
    if tool == "edit":
        return "Edit", {"file_path": x.get("filePath", ""), "old_string": x.get("oldString", ""),
                        "new_string": x.get("newString", "")}
    if tool == "write":
        return "Write", {"file_path": x.get("filePath", ""), "content": x.get("content", "")}
    if tool == "task":
        return "Task", {"description": x.get("description", ""), "prompt": x.get("prompt", ""),
                        "subagent_type": x.get("subagent_type", "general-purpose")}
    if tool == "todowrite":
        return "TodoWrite", {"todos": x.get("todos", [])}
    if tool == "webfetch":
        return "WebFetch", {"url": x.get("url", ""), "prompt": ""}
    if tool == "websearch":
        return "WebSearch", {"query": x.get("query", "")}
    if tool == "question":
        return "AskUserQuestion", x
    m = _mcp(tool)
    return (m, x) if m else (tool, x)


def opencode(path: Path, sid: str) -> tuple[list[dict], list[int], list[int]]:
    d = json.loads(path.read_text())
    out, idx, comps = _Out(sid, (d.get("info") or {}).get("directory", "")), [], []
    for i, m in enumerate(d.get("messages", [])):
        idx.append(len(out.rows))
        info, parts = m.get("info") or {}, m.get("parts") or []
        ts = _ms((info.get("time") or {}).get("created"))
        role = info.get("role")
        if role == "user":
            if any(p.get("type") == "compaction" for p in parts):
                comps.append(i)
                continue
            texts = [p.get("text", "") for p in parts if p.get("type") == "text" and not p.get("synthetic")]
            texts += [f"[attached file: {p.get('filename') or p.get('url', '')}]"
                      for p in parts if p.get("type") == "file"]
            if any(t.strip() for t in texts):
                out.add("user", "\n".join(texts), ts)
            continue
        if info.get("summary") is True:  # compaction summary
            text = "\n".join(p.get("text", "") for p in parts if p.get("type") == "text")
            out.add("user", "This session is being continued from a previous conversation that ran out of context. "
                    "The summary below covers the earlier portion of the conversation.\n\n" + text, ts,
                    isCompactSummary=True)
            continue
        for p in parts:
            if p.get("type") == "text" and p.get("text", "").strip() and not p.get("synthetic"):
                out.add("assistant", [{"type": "text", "text": p["text"]}], ts)
            elif p.get("type") == "tool":
                st = p.get("state") or {}
                name, inp = _oc_tool(p.get("tool", "tool"), st.get("input") or {})
                res = st.get("output") if st.get("status") == "completed" else st.get("error", st.get("status", ""))
                res = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False)
                code = (st.get("metadata") or {}).get("exit") if p.get("tool") == "bash" else None
                failed = st.get("status") == "error" or (isinstance(code, int) and code != 0)
                if isinstance(code, int) and code != 0:  # Claude Code's convention, read by the replay broker
                    res = f"Exit code {code}\n{res}"
                out.tool(name, inp, res, _ms((st.get("time") or {}).get("start")) or ts,
                         p.get("callID") or p.get("id") or str(i), is_error=failed)
    idx.append(len(out.rows))
    return out.rows, idx, comps


# ------------------------------------------------------------------ entry point

def claude_lines(point, pool: Path | None = None) -> Native:
    pool = pool or config.pool_dir()
    f = pool / "transcripts" / f"{point.session_id}.jsonl"
    s, e = point.turn_line_range
    if point.agent == "Claude Code":
        lines = []
        for raw in f.read_text(encoding="utf-8").splitlines():
            try:
                lines.append(json.loads(raw))
            except json.JSONDecodeError:
                lines.append({})
        return Native(lines, tuple(point.context_line_range or (0, s)), (s, e), "claude")
    conv = {"Codex": codex, "OpenCode": opencode}.get(point.agent)
    if conv is None:
        raise NotImplementedError(f"{point.agent} transcripts are not supported")
    rows, idx, comps = conv(f, point.session_id)
    c0 = max([c for c in comps if c < s], default=None)
    start = idx[c0] if c0 is not None else 0
    if point.agent == "OpenCode" and c0 is not None:  # the summary message follows the compaction message
        start = idx[c0 + 1]
    return Native(rows, (start, idx[s]), (idx[s], idx[e] if e < len(idx) else len(rows)),
                  "codex" if point.agent == "Codex" else "opencode")


def write_session(n: Native, out: Path, session_id: str, cwd: str = "/app") -> int:
    """The visible context as a resumable Claude Code session (as make_history.py does for Claude Code points):
    each entry's cwd / sessionId rewritten, the first entry's parentUuid cleared. Returns the number of entries."""
    a, b = n.context_range
    rows = [dict(e) for e in n.lines[a:b]]
    for i, e in enumerate(rows):
        e["cwd"], e["sessionId"] = cwd, session_id
        if i == 0:
            e["parentUuid"] = None
    out.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in rows))
    return len(rows)
