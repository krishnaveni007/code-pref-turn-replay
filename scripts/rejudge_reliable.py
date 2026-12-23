#!/usr/bin/env python3
"""Re-judge only the trials whose replay was reliable (the Haiku replay check rated it ok), leaving the trials derailed
by external blocks / broken environments / memory issues behind.

Reliable (condition, point) = the re-run's verdict if a re-run exists and is ok (judge the re-run trial), else the
first run's verdict if ok (judge the first-run trial). Writes reports/eval/reliable_trials.json and
reports/eval/rejudge_summary.json. Rubrics are built first, once per point, so concurrent trials do not build twice.

  .venv/bin/python scripts/rejudge_reliable.py [--dry-run] [--workers 6] [--force]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from tre.judge import rubric as rb  # noqa: E402
from tre.judge.run import judge_trial  # noqa: E402

VAL, RVAL = ROOT / "reports/eval/replay_validity.json", ROOT / "reports/eval/rerun_validity.json"


def reliable() -> list[dict]:
    first, rerun = json.loads(VAL.read_text()), json.loads(RVAL.read_text()) if RVAL.exists() else {}
    out = []
    for key, v in sorted(first.items()):
        cond, slug = key.split("__", 1)
        if rerun.get(key, {}).get("verdict") == "ok":
            d, src = ROOT / "jobs/eval_rerun" / f"{key}__a1", "rerun"
        elif v.get("verdict") == "ok":
            d, src = ROOT / "jobs/eval" / f"{key}__a1", "first"
        else:
            continue
        if d.exists():
            out.append({"key": key, "condition": cond, "slug": slug, "source": src, "dir": str(d)})
    return out


def trial_dir(job: Path) -> Path | None:
    inner = [p for p in job.iterdir() if p.is_dir() and (p / "result.json").exists()]
    return inner[0] if inner else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    items = reliable()
    pts = {}
    for it in items:
        it["trial"] = trial_dir(Path(it["dir"]))
        it["point"] = json.loads((ROOT / "tasks" / it["slug"] / "tests" / "point.json").read_text())
        pts[it["point"]["point_id"]] = it["point"]
    items = [it for it in items if it["trial"]]
    (ROOT / "reports/eval/reliable_trials.json").write_text(json.dumps(
        [{k: (str(v) if k == "trial" else v) for k, v in it.items() if k != "point"} for it in items], indent=1))
    print(f"{len(items)} reliable trials, {len(pts)} points;", dict(Counter(i["condition"] for i in items)),
          dict(Counter(i["source"] for i in items)), flush=True)
    if a.dry_run:
        return
    with cf.ThreadPoolExecutor(a.workers) as ex:  # rubrics first: one build per point
        for pid, f in zip(pts, [ex.submit(rb.build_rubric, p) for p in pts.values()]):
            try:
                f.result()
            except Exception as e:  # noqa: BLE001 - reported; the trials of that point then fail below
                print(json.dumps({"rubric_error": pid, "error": repr(e)[:200]}), flush=True)

    def one(it):
        try:
            return {**judge_trial(it["trial"], force=a.force), "key": it["key"], "source": it["source"]}
        except Exception as e:  # noqa: BLE001
            return {"key": it["key"], "status": "error", "error": repr(e)[:300]}

    res = []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(one, items):
            res.append(r)
            print(json.dumps({k: r.get(k) for k in ("key", "status", "adheres", "pushback_likely", "memory_recall", "error")}),
                  flush=True)
    by = defaultdict(list)
    for r in res:
        if r.get("pushback_likely") not in (None, -1):
            by[r["key"].split("__")[0]].append(r["pushback_likely"])
    summ = {"n": len(res), "errors": sum(r.get("status") == "error" for r in res),
            "cost_usd": round(sum(r.get("judge_cost_usd") or 0 for r in res), 2),
            "pushback_mean_by_condition": {c: round(sum(v) / len(v), 3) for c, v in by.items()}, "rows": res}
    (ROOT / "reports/eval/rejudge_summary.json").write_text(json.dumps(summ, indent=1, default=str))
    print(json.dumps({k: v for k, v in summ.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
