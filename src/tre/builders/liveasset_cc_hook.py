#!/usr/bin/env python3
"""LiveAsset Claude Code hook (our port; LiveAsset ships only a Codex integration). Installed in the replay container
as /opt/condition/liveasset_cc_hook.py next to LiveAsset's own Codex plugin code (/opt/condition/liveasset/).

It runs LiveAsset's Codex hook logic UNCHANGED (`hook()` and `Service` in scripts/liveasset.py: UserPromptSubmit
match + injection, Stop check + {"decision": "block"} revision with the stall rule and the 2 x #intents cap) and
replaces only what is Codex-specific:
  - import_rollout: parses the Claude Code session transcript (user text, assistant text, tool_use/tool_result
    pairs; tool output cut at 2,000 characters as in their adapter) instead of a Codex rollout;
  - CodexModel: a tool-free `claude -p` call (Sonnet 5.5, the actor model, as the paper uses the actor model) made
    by the root-owned model proxy (model_proxy.py; Claude Code strips the OAuth token from hook environments) in a
    fresh config dir (no hooks, no plugins, no recursion); every call's usage goes to /logs/agent/liveasset_calls.jsonl;
  - turn ids: Claude Code sends none, so UserPromptSubmit mints one and Stop reuses it;
  - Claude Code delivers background-task notifications (`<task-notification>`) and other synthetic messages as
    UserPromptSubmit events; they are not user requests (Codex has no such events), so they are skipped.
PostToolUse re-matching is not installed (a replay is one user turn; off by default in our design).
"""
import asyncio
import json
import os
import shutil
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

HERE = Path("/opt/condition")
sys.path.insert(0, str(HERE / "liveasset" / "scripts"))
import liveasset as L  # noqa: E402  (LiveAsset's Codex plugin script, unmodified)

STORE = Path("/tmp/liveasset-store")
LEDGER = Path("/logs/agent/liveasset_calls.jsonl")
MODEL = os.environ.get("TRE_LIVEASSET_MODEL", "claude-sonnet-5-5")
SYSTEM = "Reply with only the JSON value the message asks for: no prose before or after it, no code fences."
PROXY = "http://127.0.0.1:7788/call"  # root-owned model proxy (model_proxy.py): hooks get no OAuth token
SKIP_USER = ("<command-", "<local-command", "<system-reminder", "Caveat:", "<task-notification", "[Request interrupted",
             "<bash-", "LiveAsset: continue from")


def claude_rollout(path):
    rows, calls = [], {}
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") not in {"user", "assistant"} or e.get("isMeta") or e.get("isSidechain"):
            continue
        content = (e.get("message") or {}).get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        for b in blocks:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and b.get("text", "").strip():
                text = b["text"]
                if e["type"] == "user" and text.lstrip().startswith(SKIP_USER):
                    continue
                rows.append({"role": e["type"], "content": text, "timestamp": e.get("timestamp")})
            elif b.get("type") == "tool_use":
                calls[b.get("id")] = b
            elif b.get("type") == "tool_result":
                c = b.get("content")
                text = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
                shown = text[:2000] + (f"\n[observation truncated; {len(text) - 2000} characters omitted]"
                                       if len(text) > 2000 else "")
                call = calls.get(b.get("tool_use_id"), {})
                rows.append({"role": "tool", "kind": "tool_event", "name": call.get("name", "tool"),
                             "arguments": call.get("input", {}), "result_summary": shown,
                             "observation_sha256": L.digest(text)})
    return rows


class ClaudeModel:
    def __init__(self, root, *, model=None, effort=None, deadline=None):
        self.root, self.deadline = Path(root), deadline

    async def chat(self, messages):
        return await asyncio.to_thread(self.call, messages)

    def call(self, messages):
        prompt = "\n\n".join(m["content"] for m in messages)
        t0 = time.time()
        req = urllib.request.Request(PROXY, data=json.dumps({"prompt": prompt, "system": SYSTEM, "model": MODEL})
                                     .encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=560) as r:
            d = json.loads(r.read())
        usage = {"in": 0, "cache_read": 0, "out": 0}
        for mu in (d.get("modelUsage") or {}).values():
            usage["in"] += mu.get("inputTokens", 0) + mu.get("cacheCreationInputTokens", 0)
            usage["cache_read"] += mu.get("cacheReadInputTokens", 0)
            usage["out"] += mu.get("outputTokens", 0)
        with open(LEDGER, "a") as f:
            f.write(json.dumps({"t": time.time(), "seconds": round(time.time() - t0, 1), "model": MODEL,
                                "cost_usd": d.get("total_cost_usd") or 0.0, **usage,
                                "is_error": bool(d.get("is_error")),
                                "error": str(d.get("result"))[:200] if d.get("is_error") else None,
                                "kind": "check" if prompt.startswith("Judge the agent's CURRENT result:") else "match"})
                    + "\n")
        if d.get("is_error"):
            raise RuntimeError(str(d.get("result"))[:300])
        return SimpleNamespace(content=d["result"])


def main():
    event = json.load(sys.stdin)
    if not STORE.exists():
        STORE.mkdir(parents=True)
        shutil.copy(HERE / "liveasset_asset.json", STORE / "asset.json")
    L.import_rollout = claude_rollout
    L.CodexModel = ClaudeModel
    name = event.get("hook_event_name")
    turn = STORE / "current_turn"
    if name == "UserPromptSubmit" and str(event.get("prompt", "")).lstrip().startswith(SKIP_USER):
        with open("/logs/agent/liveasset_hook.jsonl", "a") as f:
            f.write(json.dumps({"t": time.time(), "event": name, "skipped": "synthetic prompt"}) + "\n")
        print("{}")
        return
    if name == "UserPromptSubmit":
        event["turn_id"] = uuid.uuid4().hex
        turn.write_text(event["turn_id"])
    elif name == "Stop":
        event["turn_id"] = turn.read_text() if turn.exists() else None
        if event.get("last_assistant_message") is None:
            event.pop("last_assistant_message", None)
    try:
        result = asyncio.run(L.hook(event, STORE))
    except Exception as exc:  # same fallback as their main(): never break the agent's turn
        L.save(STORE / "errors" / f"{uuid.uuid4().hex}.json", {"event": name, "error": repr(exc)[:2000]})
        result = {"systemMessage": f"LiveAsset check unavailable ({type(exc).__name__}); this turn was not verified."}
    with open("/logs/agent/liveasset_hook.jsonl", "a") as f:
        f.write(json.dumps({"t": time.time(), "event": name, "output": result}, ensure_ascii=False)[:20000] + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
