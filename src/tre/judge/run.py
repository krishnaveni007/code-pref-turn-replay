"""Judge one finished trial dir (used by scripts/judge.py and `replay run` / `replay judge`)."""

from __future__ import annotations

import json
from pathlib import Path

from tre import config
from tre.aux import prompt_hash
from tre.judge import evidence
from tre.judge import rubric as rb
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
    slug = res["task_name"].split("/", 1)[-1]
    task = config.REPO / "tasks" / slug
    p = json.loads((task / "tests" / "point.json").read_text())
    if jf.exists() and not force:
        old = json.loads(jf.read_text())
        if old.get("judge_prompt_hash") == prompt_hash(PROMPT) and \
                old.get("pushback_prompt_hash") == prompt_hash(rb.PUSHBACK_PROMPT) and \
                old.get("rubric_prompt_hash") == rb.rubric_hash(p):
            return {"trial": trial.name, "status": "skipped (already judged)"}
    msg = (task / "instruction.md").read_text()
    ev = evidence.trial_turn(trial, msg)
    j = judge(p, ev, msg, ev.get("context", ""))
    md = find(res, "metadata") or {}
    # v3: rubric-based pushback score + memory recall, for corrections and unprompted points alike
    r = rb.build_rubric(p)
    pb = rb.judge_pushback(r, p, ev, msg, ev.get("context", ""))
    j["judgment"] = {**j["judgment"], "pushback_likely_v2": j["judgment"].get("pushback_likely"),
                     "pushback_likely": pb["pushback_likely"], "pushback_rationale": pb["summary"],
                     "pushback_verdicts": pb["verdicts"], "pushback_breakdown": pb["pushback_breakdown"]}
    extra = {"pushback_prompt_hash": pb["pushback_prompt_hash"], "rubric_prompt_hash": r["rubric_prompt_hash"]}
    rec_cost = 0.0
    if (md.get("condition") or "none") != "none":  # nothing to recall without a memory condition
        rec = evidence.delivered_context(trial, msg)
        j["judgment"]["recall"] = rb.judge_recall(r, p, rec) | {"n_delivered": len(rec),
                                                               "routes": sorted({d["route"] for d in rec})}
        rec_cost = j["judgment"]["recall"].get("cost_usd", 0)
    j["judge_fresh_cost_usd"] = round(j["judge_fresh_cost_usd"] + pb["cost_usd"] + rec_cost, 4)
    j["judge_cost_usd"] += pb["cost_usd"] + rec_cost
    hooks = trial / "agent" / "liveasset_hook.jsonl"
    if hooks.exists() and "context_injected" not in (md.get("test_time_aux") or {}):  # trials run before the field
        from tre.harbor_agent import _injected
        outs = [json.loads(x) for x in hooks.read_text().splitlines() if x.strip()]
        md = {**md, "test_time_aux": {**(md.get("test_time_aux") or {}), "context_injected": _injected(outs)}}
    rw = rewards(j, trial_metrics(md))
    write_trial(trial, {**j, **extra, "point_id": p["point_id"], "trial": trial.name}, rw)
    return {"trial": trial.name, "point_id": p["point_id"], "condition": md.get("condition"), **rw,
            "judge_cost_usd": j["judge_fresh_cost_usd"]}
