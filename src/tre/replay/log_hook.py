#!/usr/bin/env python3
"""Claude Code hook that logs every hook event of the replayed turn to /logs/agent/replay/hooks.jsonl.

Installed in every condition (via --settings); conditions add their own hooks next to it. Logs metadata only:
event, session, source, prompt length/sha1, stop_hook_active.
"""
import hashlib
import json
import os
import sys
import time

try:
    d = json.load(sys.stdin)
except Exception:
    d = {}
p = d.get("prompt") or ""
row = {"t": round(time.time(), 3), "event": d.get("hook_event_name"), "session_id": d.get("session_id"),
       "source": d.get("source"), "stop_hook_active": d.get("stop_hook_active"), "prompt_len": len(p),
       "prompt_sha1": hashlib.sha1(p.encode()).hexdigest()[:12] if p else None}
os.makedirs("/logs/agent/replay", exist_ok=True)
with open("/logs/agent/replay/hooks.jsonl", "a") as fh:
    fh.write(json.dumps(row) + "\n")
