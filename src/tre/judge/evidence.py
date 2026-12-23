"""What the judge sees of one agent turn, from Claude Code session lines (the same code for the original recorded turn
in the pool transcript and for a replayed trial's session transcript).

turn(entries) -> {"final_reply", "actions", "n_tool_calls", "n_tool_errors", "n_messages"}: main-chain entries only
(subagent sidechains are seen through their Task results). `actions` is an ordered log of the agent's messages and
abbreviated tool calls; `final_reply` = the agent's text after its last tool call (else its last text). Long items are
cut; the log is capped at ACTIONS_CHARS (head and tail kept).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ACTIONS_CHARS = 40_000
REPLY_CHARS = 12_000
DIFF_CHARS = 15_000
SYNTHETIC = ("<command-", "<local-command", "<system-reminder", "Caveat:", "<task-notification", "[Request interrupted",
             "<bash-")


def _cut(s: str, n: int) -> str:
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + f" [... {len(s) - n} more chars]"


def _blocks(e: dict) -> list[dict]:
    c = (e.get("message") or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in (c or []) if isinstance(b, dict)]


def _tool(b: dict) -> str:
    name, x = b.get("name", "tool"), b.get("input") or {}
    if name == "Bash":
        return f"Bash: {_cut(x.get('command', ''), 400)}"
    if name in ("Edit", "MultiEdit"):
        edits = x.get("edits") or [{"old_string": x.get("old_string", ""), "new_string": x.get("new_string", "")}]
        return f"{name} {x.get('file_path', '')}: " + " | ".join(
            f"-{_cut(e.get('old_string', ''), 200)!r} +{_cut(e.get('new_string', ''), 300)!r}" for e in edits[:3])
    if name == "Write":
        return f"Write {x.get('file_path', '')}: {_cut(x.get('content', ''), 400)!r}"
    if name in ("Read", "Glob", "Grep", "LS"):
        return f"{name} {_cut(x.get('file_path') or x.get('pattern') or x.get('path') or '', 200)}"
    if name in ("Task", "Agent"):
        what = x.get("description", "") + " — " + x.get("prompt", "")
        return f"{name} ({x.get('subagent_type', '')}): {_cut(what, 400)}"
    if name == "TodoWrite":
        todos = "; ".join(f"[{t.get('status', '')}] {t.get('content', '')}" for t in x.get("todos", []))
        return "TodoWrite: " + todos[:600]
    return f"{name}: {_cut(x, 300)}"


def is_user_prompt(e: dict) -> bool:
    if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain"):
        return False
    texts = [b.get("text", "") for b in _blocks(e) if b.get("type") == "text"]
    return bool(texts) and not any(b.get("type") == "tool_result" for b in _blocks(e)) and \
        not texts[0].lstrip().startswith(SYNTHETIC)


def turn(entries: list[dict]) -> dict:
    acts, texts_after_tool, last_text = [], [], ""
    n_tools = n_err = n_msg = 0
    for e in entries:
        if e.get("isSidechain") or e.get("type") not in ("user", "assistant"):
            continue
        for b in _blocks(e):
            t = b.get("type")
            if e["type"] == "assistant" and t == "text" and b.get("text", "").strip():
                n_msg += 1
                last_text = b["text"]
                texts_after_tool.append(b["text"])
                acts.append(f"[agent says] {_cut(b['text'], 600)}")
            elif e["type"] == "assistant" and t == "tool_use":
                n_tools += 1
                texts_after_tool = []
                acts.append(f"[tool] {_tool(b)}")
            elif e["type"] == "user" and t == "tool_result" and b.get("is_error"):
                n_err += 1
                acts.append(f"[tool error] {_cut(b.get('content', ''), 200)}")
            elif e["type"] == "user" and t == "text" and not e.get("isMeta") and b.get("text", "").strip():
                acts.append(f"[user/system message] {_cut(b['text'], 300)}")
    log = "\n".join(acts)
    if len(log) > ACTIONS_CHARS:
        head, tail = ACTIONS_CHARS // 4, 3 * ACTIONS_CHARS // 4
        log = log[:head] + "\n[... middle of the action log omitted ...]\n" + log[-tail:]
    final = "\n\n".join(texts_after_tool) or last_text
    return {"final_reply": _cut(final, REPLY_CHARS), "actions": log or "(no actions)", "n_tool_calls": n_tools,
            "n_tool_errors": n_err, "n_messages": n_msg}


def read_jsonl(p: Path) -> list[dict]:
    out = []
    for line in p.read_text(errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def trial_turn(trial: Path, replay_message: str) -> dict:
    """The replayed turn in a Harbor trial dir: entries after the last user prompt equal to the replay message."""
    files = sorted((trial / "agent" / "sessions" / "projects" / "-app").glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"no session transcript in {trial}")
    f = max(files, key=lambda p: p.stat().st_size)
    es = read_jsonl(f)
    key = " ".join(replay_message.split())[:200]
    starts = [i for i, e in enumerate(es) if is_user_prompt(e) and
              " ".join(" ".join(b.get("text", "") for b in _blocks(e) if b.get("type") == "text").split())
              .startswith(key)]
    if not starts:
        raise ValueError(f"replay message not found in {f}")
    out = turn(es[starts[-1] + 1:])
    out["context"] = context_before(es[:starts[-1]])
    diff = trial / "agent" / "replay" / "turn_diff.patch"
    stat = trial / "agent" / "replay" / "turn_diff_stat.txt"
    out["diff"] = _cut(diff.read_text(errors="replace"), DIFF_CHARS) if diff.exists() else ""
    out["diff_stat"] = stat.read_text(errors="replace").strip() if stat.exists() else ""
    return out


def context_before(entries: list[dict], n_chars: int = 1500) -> str:
    """The agent's last message before the turn (what the developer was replying to)."""
    for e in reversed(entries):
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            t = [b.get("text", "") for b in _blocks(e) if b.get("type") == "text" and b.get("text", "").strip()]
            if t:
                return t[-1][-n_chars:]
    return ""


MEMORY_MARKERS = ("/memory/", "/.claude/skills/", "/skills/", "MEMORY.md", "CLAUDE.md")


def _result_text(b: dict) -> str:
    c = b.get("content", "")
    if isinstance(c, list):
        c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)


def memory_reads(entries: list[dict], n_chars: int = 3000) -> list[dict]:
    """Main-chain tool calls that touch memory or skill files (Read / Grep / Glob / Bash), each with what it
    returned: [{"tool", "target", "result"}]. Used by the memory-recall metric."""
    calls, out = {}, []
    for e in entries:
        if e.get("isSidechain") or e.get("type") not in ("user", "assistant"):
            continue
        for b in _blocks(e):
            if e["type"] == "assistant" and b.get("type") == "tool_use":
                x = b.get("input") or {}
                tgt = x.get("file_path") or x.get("path") or x.get("pattern") or x.get("command") or ""
                if b.get("name") in ("Read", "Grep", "Glob", "LS", "Bash") and any(m in str(tgt) for m in MEMORY_MARKERS):
                    calls[b.get("id")] = {"tool": b.get("name"), "target": _cut(str(tgt), 300), "result": ""}
                    out.append(calls[b["id"]])
            elif e["type"] == "user" and b.get("type") == "tool_result" and b.get("tool_use_id") in calls:
                calls[b["tool_use_id"]]["result"] = _cut(_result_text(b), n_chars)
    return out


def trial_memory_reads(trial: Path, replay_message: str) -> list[dict]:
    files = sorted((trial / "agent" / "sessions" / "projects" / "-app").glob("*.jsonl"))
    if not files:
        return []
    es = read_jsonl(max(files, key=lambda p: p.stat().st_size))
    key = " ".join(replay_message.split())[:200]
    starts = [i for i, e in enumerate(es) if is_user_prompt(e) and " ".join(
        " ".join(b.get("text", "") for b in _blocks(e) if b.get("type") == "text").split()).startswith(key)]
    return memory_reads(es[starts[-1] + 1:]) if starts else []


def _skill_description(md: str) -> str:
    m = re.search(r"^---\s*\n(.*?)\n---", md, re.S)
    d = re.search(r"^description:\s*(.+?)(?=\n\w[\w-]*:|\Z)", m.group(1) if m else md[:1500], re.S | re.M)
    return " ".join(d.group(1).split()) if d else ""


def delivered_context(trial: Path, replay_message: str, n_chars: int = 3000) -> list[dict]:
    """Everything the method put in front of the agent in the replayed turn, by route:
      auto-loaded memory index   condition artifacts memory/MEMORY.md (Claude Code loads it without a tool call)
      skill description          name + description of each skill the condition installed (the skill listing)
      hook context               UserPromptSubmit / other hook additionalContext attachments (TellOnce, Mem0, LiveAsset)
      hook feedback              a blocking hook's message to the agent (LiveAsset revision request)
      invoked skill              skill body Claude Code loaded when the agent invoked a skill
      opened file                memory / skill files the agent read (Read, Grep, Bash), with what they returned
    Repo CLAUDE.md files (instructions / nested_memory) are not the method's, so they are left out.
    [{"route", "source", "text"}]"""
    out: list[dict] = []
    cond = None
    try:
        cond = (json.loads((trial / "config.json").read_text()).get("agent", {}).get("kwargs") or {}).get("condition_dir")
    except (OSError, json.JSONDecodeError):
        pass
    if cond and Path(cond).exists():
        mi = Path(cond) / "memory" / "MEMORY.md"
        if mi.exists():
            out.append({"route": "auto-loaded memory index", "source": "MEMORY.md", "text": _cut(mi.read_text(), 9000)})
        for sk in sorted((Path(cond) / "skills").glob("*/SKILL.md")):
            out.append({"route": "skill description", "source": sk.parent.name,
                        "text": f"{sk.parent.name}: {_skill_description(sk.read_text())}"})
    files = sorted((trial / "agent" / "sessions" / "projects" / "-app").glob("*.jsonl"))
    if files:
        es = read_jsonl(max(files, key=lambda p: p.stat().st_size))
        key = " ".join(replay_message.split())[:200]
        starts = [i for i, e in enumerate(es) if is_user_prompt(e) and " ".join(
            " ".join(b.get("text", "") for b in _blocks(e) if b.get("type") == "text").split()).startswith(key)]
        if starts:
            turn_es = es[starts[-1]:]
            for e in turn_es:
                for b in _blocks(e) if e.get("isMeta") and e.get("type") == "user" else []:
                    tx = b.get("text", "") if b.get("type") == "text" else ""
                    if tx.startswith("Base directory for this skill:"):  # the body a Skill tool call loads
                        first = tx.split("\n", 1)[0]
                        out.append({"route": "invoked skill", "source": first.rsplit("/", 1)[-1],
                                    "text": _cut(tx, n_chars)})
                a = e.get("attachment") or {}
                t = a.get("type")
                if t == "hook_additional_context":
                    c = a.get("content")
                    out.append({"route": "hook context", "source": a.get("hookName", "hook"),
                                "text": _cut("\n".join(c) if isinstance(c, list) else str(c), n_chars)})
                elif t == "hook_blocking_error":
                    out.append({"route": "hook feedback", "source": a.get("hookName", "hook"),
                                "text": _cut(json.dumps(a.get("blockingError"), ensure_ascii=False), n_chars)})
                elif t == "invoked_skills":
                    for s in a.get("skills") or []:
                        out.append({"route": "invoked skill", "source": s.get("name", ""),
                                    "text": _cut(s.get("content", ""), n_chars)})
            out += [{"route": "opened file", "source": f"{r['tool']} {r['target']}", "text": r["result"] or
                     "(no result recorded)"} for r in memory_reads(turn_es[1:], n_chars)]
    return out
