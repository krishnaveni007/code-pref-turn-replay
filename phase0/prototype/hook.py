"""Prototype hook: log every hook event to /logs/agent/hooks.log (no message text, only length + hash).

On UserPromptSubmit with TRE_CANARY set, it also injects additionalContext asking for a marker line, to prove that
hook-injected context reaches the model on a resumed `-p` turn (TellOnce/LiveAsset/Mem0 depend on this channel).
"""

import hashlib
import json
import os
import sys
import time

d = json.load(sys.stdin)
ev = d.get("hook_event_name")
p = d.get("prompt") or ""
rec = {"ts": time.time(), "event": ev, "session_id": d.get("session_id"), "source": d.get("source"),
       "cwd": d.get("cwd"), "transcript_path": d.get("transcript_path"), "stop_hook_active": d.get("stop_hook_active"),
       "prompt_len": len(p), "prompt_sha1": hashlib.sha1(p.encode()).hexdigest()[:12] if p else None}
with open("/logs/agent/hooks.log", "a") as f:
    f.write(json.dumps(rec) + "\n")
if ev == "UserPromptSubmit" and os.environ.get("TRE_CANARY"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
          f"Replay-harness check: end your final reply with the line [{os.environ['TRE_CANARY']}] on its own."}}))
