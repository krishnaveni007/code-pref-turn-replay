#!/usr/bin/env python3
"""Re-audit every non-ok trial verdict with a stronger model, twice, with an explicit severity rubric.
Writes reports/eval/reaudit_validity.json {key: {run1, run2, agree, final}}; only trials whose newest verdict is non-ok."""
import concurrent.futures as cf, glob, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import check_replay_validity as cv
from check_replay_validity import ROOT, evidence
import subprocess

MODEL = os.environ.get("REAUDIT_MODEL", "claude-sonnet-5-5")
OUT = ROOT / "reports/eval/reaudit_validity.json"
RUBRIC = """

SEVERITY RUBRIC (apply strictly):
- ok/none: nothing material blocked the agent.
- ok/minor: some errors or missing tools, but the agent still did the core of the request (read, analysed, edited, answered).
- external_block/minor: the core work was done but verification was impossible because a tool or host was missing (tests, browser, compiler).
- external_block/major: the agent could NOT do the core of the request because the needed data, host, credential or tool was unavailable, and its answer is speculative or empty as a result.
- Errors the agent caused itself (bad code, wrong flags, its own workaround attempts) are NOT environment blocks.
Judge only from the evidence given; if it is thin, say ok/minor rather than guessing a block."""
cv.PROMPT = cv.PROMPT + RUBRIC
cv.MODEL = MODEL

DIRS = [ROOT / "jobs/eval_rerun2", ROOT / "jobs/eval_rerun", ROOT / "jobs/eval"]
SRC = [("replay_validity.json", None), ("rerun_validity.json", None), ("rerun2_validity.json", None)]


def newest():
    V, where = {}, {}
    for f, _ in SRC:
        d = json.load(open(ROOT / "reports/eval" / f))
        for k, v in d.items():
            V[k] = v; where[k] = f
    return V, where


def trial_dir(key):
    cond, slug = key.split("__", 1)
    for D in DIRS:
        p = D / f"{cond}__{slug}__a1"
        if p.exists() and evidence(p, cond):
            return p, cond
    return None, cond


def main():
    V, where = newest()
    cache = json.load(open(OUT)) if OUT.exists() else {}
    todo = []
    for k, v in V.items():
        if v["verdict"] == "ok" or k in cache:
            continue
        d, cond = trial_dir(k)
        if d is None:
            print("no dir", k); continue
        todo.append((k, evidence(d, cond)))
    print(len(todo), "to re-audit", flush=True)

    def both(ev):
        return [cv.ask(ev), cv.ask(ev)]
    with cf.ThreadPoolExecutor(6) as ex:
        futs = {ex.submit(both, ev): k for k, ev in todo}
        for i, f in enumerate(cf.as_completed(futs), 1):
            k = futs[f]
            try:
                a, b = f.result()
            except Exception as e:
                print("err", k, e); continue
            key = lambda x: (x["verdict"], x["severity"])
            agree = key(a) == key(b)
            cache[k] = {"old": V[k], "run1": a, "run2": b, "agree": agree}
            if i % 10 == 0:
                OUT.write_text(json.dumps(cache, indent=1)); print(i, flush=True)
    OUT.write_text(json.dumps(cache, indent=1))
    from collections import Counter
    print(Counter((v["run1"]["verdict"], v["run1"]["severity"], v["agree"]) for v in cache.values()))


main()
