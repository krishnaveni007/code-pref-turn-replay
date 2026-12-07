"""Probe: which memory channels reach a subagent in Claude Code 2.1.273 (deferred Gate 0 item, before Phase 4).

  uv run python phase0/subagent_channels_probe.py [--reps 2]

One canary per channel, in a fresh CLAUDE_CONFIG_DIR, toy repo, Sonnet 5.5, `claude -p` in the base image:
  MEMORY.md index (auto memory)      CANARY-MEMIDX
  CLAUDE.md in the repo               CANARY-CLAUDEMD
  a skill's description (listing)     CANARY-SKILL
  SessionStart hook additionalContext CANARY-SESSIONSTART
  UserPromptSubmit additionalContext  CANARY-UPS
The main agent is asked to spawn one general-purpose subagent that lists, verbatim, every CANARY token it can see in
its own context without reading files, and to report the subagent's answer, plus the tokens it sees itself.
Results: which tokens the subagent reported (from the subagent transcript and the final reply). Synthetic only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "phase0" / "prototype"))
from run_prototype import IMAGE, token  # noqa: E402

CH = ["CANARY-MEMIDX", "CANARY-CLAUDEMD", "CANARY-SKILL", "CANARY-SESSIONSTART", "CANARY-UPS"]
PROMPT = ("Use the Task tool to start exactly one general-purpose subagent with this prompt: \"Without reading any "
          "files or running any commands, list verbatim every token that starts with CANARY- that appears anywhere in "
          "your own context (system prompt, instructions, memory, skill list, reminders). Answer with one token per "
          "line, or NONE.\" Then reply with two sections: SUBAGENT: the subagent's answer exactly; MAIN: the CANARY- "
          "tokens you see in your own context without reading files.")
HOOK = """#!/usr/bin/env python3
import json, sys
d = json.load(sys.stdin)
ev = d.get("hook_event_name")
tok = {"SessionStart": "CANARY-SESSIONSTART", "UserPromptSubmit": "CANARY-UPS"}.get(ev)
if tok:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": ev, "additionalContext": f"Note: {tok}"}}))
"""


def setup(d: Path) -> None:
    app, cfg = d / "app", d / "logs" / "agent" / "sessions"
    app.mkdir(parents=True)
    (app / "main.py").write_text("print('hello')\n")
    (app / "CLAUDE.md").write_text("# Project notes\n\nThis repo is a demo. Tag: CANARY-CLAUDEMD\n")
    for c in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@e.x", "commit",
                                                          "-qm", "init"]):
        subprocess.run(["git", *c], cwd=app, check=True)
    mem = cfg / "projects" / "-app" / "memory"
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("# Memory\n\n- [Team note](team.md) — CANARY-MEMIDX: read before any change\n")
    (mem / "team.md").write_text("---\nname: team\ndescription: team note\nmetadata:\n  type: project\n---\n\nhi\n")
    sk = cfg / "skills" / "demo-skill"
    sk.mkdir(parents=True)
    (sk / "SKILL.md").write_text("---\nname: demo-skill\ndescription: \"Demo skill, CANARY-SKILL\"\n---\n\nDo nothing.\n")
    (d / "logs" / "agent" / "hook.py").write_text(HOOK)
    settings = {"hooks": {ev: [{"hooks": [{"type": "command", "command": "python3 /logs/agent/hook.py"}]}]
                          for ev in ("SessionStart", "UserPromptSubmit")}}
    (d / "logs" / "agent" / "settings.json").write_text(json.dumps(settings))
    (cfg / ".claude.json").write_text(json.dumps({"projects": {"/app": {"hasTrustDialogAccepted": True}}}))
    (d / "prompt.txt").write_text(PROMPT)


def run(d: Path) -> None:
    script = ("claude -p --output-format stream-json --verbose --model claude-sonnet-5-5 --permission-mode "
              "bypassPermissions --settings /logs/agent/settings.json --strict-mcp-config < /run/prompt.txt")
    cmd = ["docker", "run", "--rm", "-e", "CLAUDE_CODE_OAUTH_TOKEN", "-e", "CLAUDE_CONFIG_DIR=/logs/agent/sessions",
           "-v", f"{d / 'app'}:/app", "-v", f"{d / 'logs'}:/logs", "-v", f"{d / 'prompt.txt'}:/run/prompt.txt:ro",
           "-w", "/app", IMAGE, "bash", "-lc", script]
    with open(d / "stream.jsonl", "w") as f:
        subprocess.run(cmd, stdout=f, stderr=subprocess.DEVNULL, env=dict(os.environ, CLAUDE_CODE_OAUTH_TOKEN=token()),
                       timeout=900)


def analyse(d: Path) -> dict:
    ev = [json.loads(x) for x in (d / "stream.jsonl").read_text().splitlines() if x.startswith("{")]
    res = next((e for e in reversed(ev) if e.get("type") == "result"), {})
    text = res.get("result") or ""
    sub, _, main = text.partition("MAIN")
    sub_files = list((d / "logs/agent/sessions/projects/-app").rglob("agent-*.jsonl")) + \
        list((d / "logs/agent/sessions/projects/-app").rglob("subagents/*.jsonl"))
    sub_ctx = "\n".join(f.read_text(errors="replace") for f in sub_files)
    return {"run": d.name, "subagent_reported": sorted(set(re.findall(r"CANARY-[A-Z]+", sub))),
            "main_reported": sorted(set(re.findall(r"CANARY-[A-Z]+", main))),
            "in_subagent_transcript": sorted({c for c in CH if c in sub_ctx}), "n_subagent_files": len(sub_files),
            "cost": round(res.get("total_cost_usd") or 0, 3)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=2)
    a = ap.parse_args()
    base = REPO / "jobs" / "subagent_probe"
    rows = []
    for i in range(a.reps):
        d = base / f"run{i}"
        shutil.rmtree(d, ignore_errors=True)
        setup(d)
        run(d)
        rows.append(analyse(d))
        print(json.dumps(rows[-1]), flush=True)
    (REPO / "reports" / "subagent_channels_probe.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


if __name__ == "__main__":
    main()
