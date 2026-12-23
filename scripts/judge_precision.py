#!/usr/bin/env python3
"""Precision of the delivered memory: of the atomic memory units the method put in front of the agent, how many are
relevant to what the rubric says was needed? Units: inline = one preference line of MEMORY.md; tellonce_select = one
selected rule (hook context); pskills_skill = one bullet of the SKILL.md body.
Relevance per unit: 1 relevant, 0.5 partly (same decision, different side/condition), 0 irrelevant.
Writes reports/eval/precision.json.   .venv/bin/python scripts/judge_precision.py [--workers 6]"""
import argparse, concurrent.futures as cf, glob, importlib.util, io, contextlib, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tre.judge import evidence, rubric as rb  # noqa: E402
spec = importlib.util.spec_from_file_location("spc", ROOT / "scripts/subset_pb_cov.py")
spc = importlib.util.module_from_spec(spec)
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(spc)
C = spc.C
T = [s for s in spc.slugs if all(spc.st(c, s, "opt") in ("ok", "minor") for c in C)]
M = [s for s in T if all(spc.pb(c, s) is not None for c in C)]
CONDS = {"ours_conf_inline": ["jobs/eval_inline47"], "tellonce_select": ["jobs/eval_rerun2", "jobs/eval_rerun", "jobs/eval"],
         "pskills_skill": ["jobs/eval_rerun2", "jobs/eval_rerun", "jobs/eval"]}
OUT = ROOT / "reports/eval/precision.json"
PROMPT = """You grade how relevant each memory unit is to ONE specific moment. A developer sent a message to a coding agent; the agent's memory method put the numbered units below in front of the agent. Decide, per unit, whether it carries the preference that was needed at this moment.

## What was needed
{NEEDED}

## Developer message at this moment
<message>
{MESSAGE}
</message>

## Units delivered to the agent
{UNITS}

## Grading
For each unit give `rel`:
- 1: the unit states the needed preference (same decision, same side), or one that directly would have avoided the pushback.
- 0.5: same decision or topic but a different side, a narrower or conditional version, or only part of what was needed.
- 0: unrelated to what was needed.
Judge only from the text. One short `why` per unit (<=15 words).
Return ONLY JSON: {{"units":[{{"i":1,"rel":0|0.5|1,"why":"..."}}, ...]}} covering every unit exactly once."""


def trial_dir(cond, s):
    for D in CONDS[cond]:
        p = ROOT / D / f"{cond}__{s}__a1"
        if p.exists():
            q = [x for x in p.iterdir() if x.is_dir() and (x / "verifier").exists()]
            if q:
                return q[0]


def units(cond, trial, msg):
    cfg = json.loads(next(iter(sorted(trial.glob("config.json")))).read_text())["agent"]["kwargs"]
    cd = Path(cfg["condition_dir"])
    if cond == "ours_conf_inline":
        return [l.strip() for l in (cd / "memory/MEMORY.md").read_text().splitlines() if l.startswith("- **")]
    if cond == "pskills_skill":
        md = next(cd.rglob("SKILL.md")).read_text()
        md = re.sub(r"\A---\n.*?\n---\n+", "", md, count=1, flags=re.S)
        return [l.strip() for l in md.splitlines() if l.startswith("- ")]
    out = []  # tellonce: the rules in the hook context
    for d in evidence.delivered_context(trial, msg):
        if d["route"] == "hook context":
            out += [m.strip() for m in re.findall(r"^\[[\w.\-]+@\d+\].*?(?=\n\n|\Z)", d["text"], flags=re.S | re.M)]
    return out


def one(item):
    cond, s = item
    trial = trial_dir(cond, s)
    msg = (ROOT / "tasks" / s / "instruction.md").read_text()
    us = units(cond, trial, msg)
    if not us:
        return f"{cond}__{s}", {"n_units": 0, "precision": None, "hit": 0, "units": []}
    p = json.loads((ROOT / "tasks" / s / "tests/point.json").read_text())
    r = rb.build_rubric(p)
    if p.get("trigger") == "correction":
        needed = (f"Why the developer pushed back: {r['why_pushback']}\nPreference that would have avoided it: {r.get('memory_needed', '')}")
    else:
        needed = f"The developer states this preference in their message (the agent did not see it): {r.get('memory_needed', '')}"
    body = "\n".join(f"{i}. {u[:700]}" for i, u in enumerate(us, 1))
    prompt = PROMPT.replace("{NEEDED}", needed).replace("{MESSAGE}", msg[:1500]).replace("{UNITS}", body)

    def check(d):
        v = d.get("units")
        if not isinstance(v, list) or sorted(x.get("i") for x in v) != list(range(1, len(us) + 1)) or any(x.get("rel") not in (0, 0.5, 1) for x in v):
            raise ValueError("units malformed")
        return d
    d, t = rb._json_call("precision", prompt, check)
    rel = {x["i"]: x for x in d["units"]}
    rows = [{"text": u[:300], "rel": rel[i + 1]["rel"], "why": rel[i + 1].get("why", "")} for i, u in enumerate(us)]
    return f"{cond}__{s}", {"n_units": len(us), "precision": round(sum(x["rel"] for x in rows) / len(rows), 4),
                            "hit": sum(x["rel"] > 0 for x in rows), "units": rows, "cost_usd": round(sum(u.cost_usd for u in t.fresh.values()), 4)}


ap = argparse.ArgumentParser(); ap.add_argument("--workers", type=int, default=6); a = ap.parse_args()
res = json.loads(OUT.read_text()) if OUT.exists() else {}
todo = [(c, s) for c in CONDS for s in M if f"{c}__{s}" not in res]
print(len(M), "turns;", len(todo), "trials to judge", flush=True)
with cf.ThreadPoolExecutor(a.workers) as ex:
    futs = {ex.submit(one, it): it for it in todo}
    for i, f in enumerate(cf.as_completed(futs), 1):
        try:
            k, v = f.result(); res[k] = v
        except Exception as e:
            print("ERR", futs[f], str(e)[:150], flush=True)
        if i % 20 == 0:
            OUT.write_text(json.dumps(res, indent=1)); print(i, flush=True)
OUT.write_text(json.dumps(res, indent=1)); print("done", len(res))
