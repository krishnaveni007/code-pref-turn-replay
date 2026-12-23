#!/usr/bin/env python3
"""Original vs re-run (sandbox fixes) for the (condition, point) pairs whose re-run has finished.

Runs the Haiku replay check on the re-run trials (cached in reports/eval/rerun_validity.json), then writes
reports/eval/rerun_comparison.{md,json}: verdict before/after, stub misses, adheres and pushback before/after.
"""
from __future__ import annotations

import concurrent.futures as cf
import glob
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from check_replay_validity import ask, evidence  # noqa: E402
from build_sample_viewer import ROOT  # noqa: E402

RERUN = ROOT / "jobs/eval_rerun"
VAL = ROOT / "reports/eval/replay_validity.json"
RVAL = ROOT / "reports/eval/rerun_validity.json"


def counts(d: Path):
    inner = [p for p in d.iterdir() if p.is_dir() and (p / "verifier").exists()][0]
    rp = inner / "agent/replay"
    n = lambda f: sum(1 for x in (rp / f).read_text().splitlines() if x.strip()) if (rp / f).exists() else 0
    miss = sum(1 for x in ((rp / "broker.jsonl").read_text().splitlines() if (rp / "broker.jsonl").exists() else [])
               if '"source": "miss"' in x)
    return {"misses": miss, "blocked": n("blocked.jsonl"), "git_ops": n("git_ops.jsonl")}


def main():
    orig = json.load(open(VAL))
    cache = json.load(open(RVAL)) if RVAL.exists() else {}
    todo = []
    for d in sorted(RERUN.glob("*__a1")):
        cond = d.name.split("__")[0]
        ev = evidence(d, cond)
        if ev is None:
            continue
        key = f"{cond}__{ev['slug']}"
        if key not in cache or cache[key]["verdict"] == "parse_error":
            todo.append((key, ev))
    print(len(todo), "re-run trials to check")
    with cf.ThreadPoolExecutor(8) as ex:
        for (k, ev), v in zip(todo, ex.map(lambda t: ask(t[1]), todo)):
            cache[k] = {**v, "reward": ev["reward"], "n_err": ev["n_err"]}
    RVAL.write_text(json.dumps(cache, indent=1))

    rows = []
    for key, new in sorted(cache.items()):
        cond, slug = key.split("__", 1)
        od = ROOT / "jobs/eval" / f"{cond}__{slug}__a1"
        if key not in orig or not od.exists():
            continue
        oev = evidence(od, cond)
        if oev is None:
            continue
        rows.append({"condition": cond, "slug": slug,
                     "verdict": [orig[key]["verdict"], new["verdict"]],
                     "reason_before": orig[key]["reason"], "reason_after": new["reason"],
                     "adheres": [oev["reward"].get("adheres"), new["reward"].get("adheres")],
                     "pushback": [oev["reward"].get("pushback_likely"), new["reward"].get("pushback_likely")],
                     "orig": counts(od), "rerun": counts(RERUN / f"{cond}__{slug}__a1")})
    (ROOT / "reports/eval/rerun_comparison.json").write_text(json.dumps(rows, indent=1))

    L = ["# Original vs re-run (sandbox fixes)", "", f"{len(rows)} (condition, point) pairs with a finished re-run.", ""]
    for cond in ("none", "ours"):
        rs = [r for r in rows if r["condition"] == cond]
        if not rs:
            continue
        before, after = Counter(r["verdict"][0] for r in rs), Counter(r["verdict"][1] for r in rs)
        trans = Counter(f"{r['verdict'][0]} -> {r['verdict'][1]}" for r in rs)
        L += [f"## {cond} (n={len(rs)})", "", f"- verdict before: {dict(before)}", f"- verdict after:  {dict(after)}",
              f"- transitions: {dict(trans)}",
              f"- stub misses (sum): {sum(r['orig']['misses'] for r in rs)} -> {sum(r['rerun']['misses'] for r in rs)}",
              f"- blocked-host hits (sum): {sum(r['orig']['blocked'] for r in rs)} -> {sum(r['rerun']['blocked'] for r in rs)}",
              f"- git ops served by the proxy (sum): {sum(r['orig']['git_ops'] for r in rs)} -> {sum(r['rerun']['git_ops'] for r in rs)}", ""]
        # adherence / pushback only where both runs were scored
        both = [r for r in rs if all(x is not None and x >= 0 for x in r["adheres"])]
        if both:
            L.append(f"- mean adheres on {len(both)} pairs scored in both: "
                     f"{sum(r['adheres'][0] for r in both)/len(both):.3f} -> {sum(r['adheres'][1] for r in both)/len(both):.3f}")
        pb = [r for r in rs if all(x in (0, 1) for x in r["pushback"])]
        if pb:
            L.append(f"- pushback rate on {len(pb)} pairs scored in both: "
                     f"{sum(r['pushback'][0] for r in pb)/len(pb):.3f} -> {sum(r['pushback'][1] for r in pb)/len(pb):.3f}")
        L += ["", "| point | verdict before -> after | adheres | pushback | misses | why (after) |", "|---|---|---|---|---|---|"]
        for r in rs:
            L.append(f"| {r['slug'][:38]} | {r['verdict'][0]} -> {r['verdict'][1]} | {r['adheres'][0]} -> {r['adheres'][1]} | "
                     f"{r['pushback'][0]} -> {r['pushback'][1]} | {r['orig']['misses']} -> {r['rerun']['misses']} | "
                     f"{r['reason_after'][:90]} |")
        L.append("")
    (ROOT / "reports/eval/rerun_comparison.md").write_text("\n".join(L))
    print("\n".join(L[:30]))


if __name__ == "__main__":
    main()
