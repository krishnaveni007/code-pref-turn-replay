#!/usr/bin/env python3
"""Rubric pushback + recall ("coverage") judge only (no adherence call) for the newest trial of every (condition, turn).
Reuses the numbers already in verifier/judge.json when that trial was judged with the rubric judge; otherwise runs
rb.judge_pushback (+ rb.judge_recall for memory conditions) and stores them in verifier/pb_cov.json.
Writes reports/eval/pb_cov_all.json {cond__slug: {...}}.

  .venv/bin/python scripts/judge_pb_cov.py [--dry-run] [--workers 6]
"""
import argparse, concurrent.futures as cf, glob, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tre import config  # noqa: E402
from tre.judge import evidence, rubric as rb  # noqa: E402

C = ["none", "ours", "ours_conf", "pskills_skill", "tellonce_select"]
DIRS = ["jobs/eval_rerun2", "jobs/eval_rerun", "jobs/eval"]  # newest first
OUT = ROOT / "reports/eval/pb_cov_all.json"
SKIP = set()


def newest():
    seen = {}
    for D in DIRS:
        for d in sorted(glob.glob(str(ROOT / D / "*__a1"))):
            name = Path(d).name[:-4]
            cond, slug = name.split("__", 1)
            if cond not in C or name in SKIP or name in seen:
                continue
            tr = [p for p in Path(d).iterdir() if p.is_dir() and (p / "result.json").exists() and (p / "verifier").exists()]
            if tr and (tr[0] / "verifier/reward.json").exists():
                seen[name] = (cond, slug, tr[0], D)
    return seen


def one(item):
    name, (cond, slug, trial, D) = item
    vf = trial / "verifier"
    cached = vf / "pb_cov.json"
    if cached.exists():
        return name, json.loads(cached.read_text()) | {"source": "cached"}
    jf = vf / "judge.json"
    if jf.exists():
        j = json.loads(jf.read_text())
        if "pushback_prompt_hash" in j:
            jd = j["judgment"]; rec = jd.get("recall") or {}
            return name, {"pushback_likely": jd.get("pushback_likely"), "blocked": (jd.get("pushback_breakdown") or {}).get("blocked"),
                          "retrieved": rec.get("retrieved") if cond != "none" else None, "source": "existing"}
    p = json.loads((ROOT / "tasks" / slug / "tests/point.json").read_text())
    msg = (ROOT / "tasks" / slug / "instruction.md").read_text()
    ev = evidence.trial_turn(trial, msg)
    r = rb.build_rubric(p)
    pb = rb.judge_pushback(r, p, ev, msg, ev.get("context", ""))
    out = {"pushback_likely": pb["pushback_likely"], "blocked": (pb.get("pushback_breakdown") or {}).get("blocked"),
           "verdicts": pb["verdicts"], "pushback_rationale": pb["summary"], "retrieved": None, "source": "fresh",
           "cost_usd": pb["cost_usd"]}
    if cond != "none":
        rec = rb.judge_recall(r, p, evidence.delivered_context(trial, msg))
        out["retrieved"] = rec.get("retrieved"); out["relevant_sources"] = rec.get("relevant_sources"); out["cost_usd"] += rec.get("cost_usd", 0)
    cached.write_text(json.dumps(out, indent=1))
    return name, out


ap = argparse.ArgumentParser(); ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--workers", type=int, default=6)
a = ap.parse_args()
items = newest()
fresh = [k for k, (c, s, t, D) in items.items() if not (t / "verifier/pb_cov.json").exists()
         and "pushback_prompt_hash" not in json.loads((t / "verifier/judge.json").read_text() if (t / "verifier/judge.json").exists() else "{}")]
print(len(items), "trials;", len(fresh), "need a fresh judge call", flush=True)
if a.dry_run:
    sys.exit()
res = json.loads(OUT.read_text()) if OUT.exists() else {}
with cf.ThreadPoolExecutor(a.workers) as ex:
    futs = {ex.submit(one, it): it[0] for it in items.items()}
    for i, f in enumerate(cf.as_completed(futs), 1):
        k = futs[f]
        try:
            n, v = f.result(); res[n] = v
        except Exception as e:
            print("ERR", k, str(e)[:150], flush=True); continue
        if i % 20 == 0:
            OUT.write_text(json.dumps(res, indent=1)); print(i, flush=True)
OUT.write_text(json.dumps(res, indent=1))
print("done", len(res))
