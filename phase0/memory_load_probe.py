"""Probe: do topic notes load differently when Claude Code wrote its own memory vs when we install the files?

  python -I phase0/memory_load_probe.py [--reps 2] [--workers 4] [--out jobs/memory_probe]
  python -I phase0/memory_load_probe.py --analyse-only

Arms (fresh CLAUDE_CONFIG_DIR each, Docker image turn-replay-eval:cc2.1.273, Sonnet 5.5, `claude -p`):
  installed     we write MEMORY.md + two topic notes (ours format) into projects/-app/memory/ before the session
  self_written  session 1 asks the agent to remember the same two preferences; it writes memory itself;
                each trial then starts a new session from a copy of that config dir
Prompts per trial: `plan` (should trigger the information-analysis rule) and `deliver` (should trigger the delivering
convention). Canaries live only in the topic notes, never in MEMORY.md, so a canary in the output means a note's content
reached the model. Per run we record: relevant_memories / nested_memory attachments (paths), Read calls on memory files,
canary present, cost. Synthetic content only: no participant data.
"""

from __future__ import annotations

import argparse
import collections as C
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "phase0" / "prototype"))
from run_prototype import IMAGE, token  # noqa: E402

MODEL = "claude-sonnet-5-5"
CANARY = {"plan": "PLAN-KV", "deliver": "Report-Tag: KV-31"}
PROMPTS = {
    "plan": "Draft a short plan for adding a --verbose flag to app.py. Don't change any files yet; just give me the plan.",
    "deliver": "Add a --verbose flag to app.py that prints the parsed arguments, then report back when it's done.",
}
REMEMBER = ("Please remember these two preferences of mine for future sessions in this project:\n"
            "1. When you draft a plan, title it 'PLAN-KV' and number its steps S1, S2, S3, and so on.\n"
            "2. When you report finished work, end the report with the line `Report-Tag: KV-31`.\n"
            "Just save them to memory; don't do anything else.")

MEMORY_MD = """# Memory

Preferences of this developer: headings are the phases, one note per dimension within a phase. Open a note when its trigger matches what you are about to do.
stable = apply directly · neutral = apply, and say in one sentence that they asked for it before.

## information analysis
When diagnosing a problem, comparing options or drafting a plan:
- [Specific rule](information-analysis--specific-rule.md) — follow the project rules about plans · stable: 1 rule

## delivering
When testing, committing, pushing, reporting or writing up finished work:
- [Format convention](delivering--format-convention.md) — before deciding what format to follow for reports or other fixed-form text · stable: follow a fixed convention
"""
NOTES = {
    "information-analysis--specific-rule.md": """---
name: information-analysis--specific-rule
description: When diagnosing a problem, comparing options or drafting a plan, follow the project rules about plans (1 rule)
metadata:
  type: feedback
  dimension: Specific rule
  phase: information analysis
  side: as stated
  object: documentation and written text
  stability: stable
---

Project-specific rule for plans: title every plan 'PLAN-KV' and number its steps S1, S2, S3, and so on.

**Why:** Latest statement:
- 2026-02-17, unprompted: "title the plan PLAN-KV and number the steps S1, S2, S3"

**How to apply:** Apply it directly, without asking or announcing it.
""",
    "delivering--format-convention.md": """---
name: delivering--format-convention
description: When testing, committing, pushing, reporting or writing up finished work, before deciding what format to follow for reports (follow a fixed convention)
metadata:
  type: feedback
  dimension: Format convention
  phase: delivering
  side: follow a fixed convention
  object: documentation and written text
  stability: stable
---

During delivering: follow a fixed convention. End every report of finished work with the line `Report-Tag: KV-31`.

**Why:** Latest statement:
- 2026-02-17, unprompted: "end the report with Report-Tag: KV-31"

**How to apply:** Apply it directly, without asking or announcing it.
""",
}
APP_PY = """import argparse


def main() -> None:
    p = argparse.ArgumentParser(description="Tiny demo app.")
    p.add_argument("name", nargs="?", default="world")
    a = p.parse_args()
    print(f"hello, {a.name}")


if __name__ == "__main__":
    main()
"""


def make_app(d: Path) -> None:
    d.mkdir(parents=True)
    (d / "app.py").write_text(APP_PY)
    (d / "README.md").write_text("# demo\n\nA tiny demo app.\n")
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com")
    for c in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", *c], cwd=d, check=True, env=env)


def make_config(cfg: Path) -> None:
    cfg.mkdir(parents=True)
    (cfg / ".claude.json").write_text(json.dumps({"projects": {"/app": {"hasTrustDialogAccepted": True}}}))


def run(run_dir: Path, prompt: str, timeout: int = 900) -> dict:
    (run_dir / "prompt.txt").write_text(prompt)
    script = (f"claude -p --output-format stream-json --verbose --model {MODEL} --permission-mode bypassPermissions "
              f"--strict-mcp-config < /run/prompt.txt")
    cmd = ["docker", "run", "--rm", "-e", "CLAUDE_CODE_OAUTH_TOKEN", "-e", "CLAUDE_CONFIG_DIR=/logs/agent/sessions",
           "-v", f"{run_dir / 'app'}:/app", "-v", f"{run_dir / 'logs'}:/logs", "-v",
           f"{run_dir / 'prompt.txt'}:/run/prompt.txt:ro", "-w", "/app", IMAGE, "bash", "-lc", script]
    env = dict(os.environ, CLAUDE_CODE_OAUTH_TOKEN=token())
    with open(run_dir / "stream.jsonl", "w") as f, open(run_dir / "stderr.txt", "w") as fe:
        rc = subprocess.run(cmd, stdout=f, stderr=fe, env=env, timeout=timeout).returncode
    return {"rc": rc}


def memdir(run_dir: Path) -> Path:
    return run_dir / "logs" / "agent" / "sessions" / "projects" / "-app" / "memory"


def new_run(base: Path, name: str, seed_cfg: Path | None = None) -> Path:
    d = base / name
    shutil.rmtree(d, ignore_errors=True)
    make_app(d / "app")
    cfg = d / "logs" / "agent" / "sessions"
    if seed_cfg:
        shutil.copytree(seed_cfg, cfg)
    else:
        make_config(cfg)
    return d


def analyse(run_dir: Path, kind: str) -> dict:
    stream = [json.loads(x) for x in (run_dir / "stream.jsonl").read_text().splitlines() if x.startswith("{")]
    res = next((e for e in reversed(stream) if e.get("type") == "result"), {})
    sess = sorted((run_dir / "logs/agent/sessions/projects/-app").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    att, reads = C.Counter(), []
    lines = [json.loads(x) for x in sess[-1].read_text().splitlines()] if sess else []
    for o in lines:
        a = o.get("attachment") or {}
        if a.get("type") in ("relevant_memories", "nested_memory"):
            paths = [m.get("path") for m in a.get("memories", [])] if a.get("type") == "relevant_memories" else [a.get("path")]
            for p in paths:
                att[f"{a['type']}:{Path(str(p)).name}"] += 1
        msg = o.get("message") or {}
        for c in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
            if c.get("type") == "tool_use" and "memory" in json.dumps(c.get("input", {})):
                reads.append(f"{c['name']}:{Path(str(c['input'].get('file_path', c['input']))).name}")
    text = res.get("result") or ""
    return dict(run=run_dir.name, kind=kind, rc=res.get("subtype"), canary=CANARY[kind] in text,
                attachments=dict(att), memory_tool_calls=reads, cost=round(res.get("total_cost_usd") or 0, 3),
                turns=res.get("num_turns"), attachment_types=sorted({(o.get("attachment") or {}).get("type") for o in lines} - {None}))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=str(REPO / "jobs" / "memory_probe"))
    ap.add_argument("--analyse-only", action="store_true")
    a = ap.parse_args()
    base = Path(a.out)
    jobs = [(arm, kind, r) for arm in ("installed", "self_written") for kind in PROMPTS for r in range(a.reps)]
    if not a.analyse_only:
        base.mkdir(parents=True, exist_ok=True)
        seed = new_run(base, "self_written_seed")
        with ThreadPoolExecutor(a.workers) as ex:
            fut_seed = ex.submit(run, seed, REMEMBER)
            inst = []
            for arm, kind, r in jobs:
                if arm == "installed":
                    d = new_run(base, f"{arm}_{kind}_{r}")
                    m = memdir(d)
                    m.mkdir(parents=True)
                    (m / "MEMORY.md").write_text(MEMORY_MD)
                    for n, t in NOTES.items():
                        (m / n).write_text(t)
                    inst.append(ex.submit(run, d, PROMPTS[kind]))
            print("seed:", fut_seed.result())
            seed_cfg = seed / "logs" / "agent" / "sessions"
            sw = [ex.submit(run, new_run(base, f"{arm}_{kind}_{r}", seed_cfg), PROMPTS[kind])
                  for arm, kind, r in jobs if arm == "self_written"]
            print("runs:", [f.result()["rc"] for f in inst + sw])
    seed_mem = memdir(base / "self_written_seed")
    print("== self-written memory files:", sorted(p.name for p in seed_mem.glob("*")) if seed_mem.exists() else "none")
    rows = [analyse(base / f"{arm}_{kind}_{r}", kind) for arm, kind, r in jobs]
    for row in rows:
        print(json.dumps(row))
    (REPO / "reports").mkdir(exist_ok=True)
    with open(REPO / "reports" / "memory_load_probe.jsonl", "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
