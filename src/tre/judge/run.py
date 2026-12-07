"""Judge one finished trial dir (used by scripts/judge.py and `replay run` / `replay judge`)."""

from __future__ import annotations

import json
from pathlib import Path

from tre import config
from tre.aux import prompt_hash
from tre.judge import evidence
from tre.judge.judge import PROMPT, judge, rewards, trial_metrics, write_trial


def find(d, k):
    if isinstance(d, dict):
        for a, b in d.items():
            if a == k:
                return b
            x = find(b, k)
            if x is not None:
                return x
    return None


def judge_trial(trial: Path, force: bool = False) -> dict | None:
    res = json.loads((trial / "result.json").read_text())
    if res.get("exception_info"):
        return {"trial": trial.name, "status": "error", "error": str(res["exception_info"])[:200]}
    jf = trial / "verifier" / "judge.json"
    if jf.exists() and not force and json.loads(jf.read_text()).get("judge_prompt_hash") == prompt_hash(PROMPT):
        return {"trial": trial.name, "status": "skipped (already judged)"}
    slug = res["task_name"].split("/", 1)[-1]
    task = config.REPO / "tasks" / slug
    p = json.loads((task / "tests" / "point.json").read_text())
    msg = (task / "instruction.md").read_text()
    ev = evidence.trial_turn(trial, msg)
    j = judge(p, ev, msg, ev.get("context", ""))
    md = find(res, "metadata") or {}
    hooks = trial / "agent" / "liveasset_hook.jsonl"
    if hooks.exists() and "context_injected" not in (md.get("test_time_aux") or {}):  # trials run before the field
        from tre.harbor_agent import _injected
        outs = [json.loads(x) for x in hooks.read_text().splitlines() if x.strip()]
        md = {**md, "test_time_aux": {**(md.get("test_time_aux") or {}), "context_injected": _injected(outs)}}
    rw = rewards(j, trial_metrics(md))
    write_trial(trial, {**j, "point_id": p["point_id"], "trial": trial.name}, rw)
    return {"trial": trial.name, "point_id": p["point_id"], "condition": md.get("condition"), **rw,
            "judge_cost_usd": j["judge_fresh_cost_usd"]}
