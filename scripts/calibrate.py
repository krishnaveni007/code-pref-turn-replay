"""Phase 5 calibration: judge the ORIGINAL recorded turns of a user's eval points (corrections should mostly fail;
unprompted ones, where the original agent saw the preference, should mostly pass), re-judge with a varied call to
measure judge agreement, and write N random judgments (originals + already-judged trials) for hand labelling.

  uv run python scripts/calibrate.py --user dspurkayastha [--jobs jobs/harbor/p4b_* ...] [--n 15] [--seed 0]

Outputs: reports/gate5/calibration_summary.json (counts, agreement; no participant text) and
inspect/calibration.md (participant text, gitignored) with blank columns for the human labels.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from tre import config
from tre.data import load_points, select
from tre.judge import evidence
from tre.judge.judge import PROMPT, judge, preference_block
from tre.replay import recordings


def point_json(p) -> dict:
    return {"point_id": p.point_id, "trigger": p.trigger, "content": p.content, "manner": p.manner,
            "corrects": p.corrects, "condition": p.condition,
            "labels": [x.model_dump() for x in p.labels.items], "history_level": p.history_level}


def original(p) -> tuple[dict, str, str]:
    lines = recordings.read_transcript(config.pool_dir() / "transcripts" / f"{p.session_id}.jsonl")
    s, e = p.turn_line_range
    return evidence.turn(lines[s + 1:e]), p.user_message, evidence.context_before(lines[:s])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="dspurkayastha")
    ap.add_argument("--jobs", nargs="*", default=[])
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    pts = sorted([p for p in select(load_points()) if p.user_id == a.user and p.agent == "Claude Code"],
                 key=lambda p: p.turn_time)
    items, rows = [], []
    for p in pts:
        pj = point_json(p)
        ev, msg, ctx = original(p)
        j1, j2 = judge(pj, ev, msg, ctx), judge(pj, ev, msg, ctx, salt="b")
        d1, d2 = j1["judgment"], j2["judgment"]
        rows.append({"point_id": p.point_id, "kind": "original", "trigger": p.trigger, "adheres": d1["adheres"],
                     "adheres_2": d2["adheres"], "pushback_likely": d1.get("pushback_likely"),
                     "pushback_likely_2": d2.get("pushback_likely"), "over_applied": d1["over_applied"],
                     "exercised": d1["exercised"], "cost": j1["judge_fresh_cost_usd"] + j2["judge_fresh_cost_usd"]})
        items.append({"pj": pj, "ev": ev, "msg": msg, "j": d1, "kind": "original turn"})
        print(json.dumps(rows[-1]), flush=True)
    for job in a.jobs:
        for t in sorted(x for x in Path(job).iterdir() if (x / "verifier" / "judge.json").exists()):
            j = json.loads((t / "verifier" / "judge.json").read_text())
            res = json.loads((t / "result.json").read_text())
            task = config.REPO / "tasks" / res["task_name"].split("/", 1)[-1]
            pj = json.loads((task / "tests" / "point.json").read_text())
            msg = (task / "instruction.md").read_text()
            ev = evidence.trial_turn(t, msg)
            items.append({"pj": pj, "ev": ev, "msg": msg, "j": j["judgment"], "kind": "replayed turn"})
            j2 = judge(pj, ev, msg, ev.get("context", ""), salt="b")["judgment"]
            rows.append({"point_id": pj["point_id"], "kind": "trial", "trigger": pj["trigger"],
                         "adheres": j["judgment"]["adheres"], "adheres_2": j2["adheres"],
                         "pushback_likely": j["judgment"].get("pushback_likely"),
                         "pushback_likely_2": j2.get("pushback_likely"),
                         "over_applied": j["judgment"]["over_applied"], "exercised": j["judgment"]["exercised"]})
    orig = [r for r in rows if r["kind"] == "original"]
    def mean(xs):
        xs = [x for x in xs if x is not None]
        return round(sum(xs) / len(xs), 3) if xs else None

    both = [r for r in rows if r["adheres"] is not None and r["adheres_2"] is not None]
    summ = {"n_judged": len(rows), "judge_prompt": PROMPT.name, "originals": {
        trig: {"n": len(g), "n_not_exercised": sum(r["adheres"] is None for r in g),
               "adheres_mean": mean(r["adheres"] for r in g),
               "pushback_likely_mean": mean(r["pushback_likely"] for r in g) if trig == "correction" else None}
        for trig in ("correction", "unprompted") if (g := [r for r in orig if r["trigger"] == trig])},
        "agreement_exercised": round(sum((r["adheres"] is None) == (r["adheres_2"] is None) for r in rows)
                                     / len(rows), 3),
        "agreement_adheres_exact": round(sum(r["adheres"] == r["adheres_2"] for r in both) / max(1, len(both)), 3),
        "agreement_adheres_within_0.5": round(
            sum(abs(r["adheres"] - r["adheres_2"]) <= 0.5 for r in both) / max(1, len(both)), 3),
        "judge_cost_originals_usd": round(sum(r.get("cost", 0) for r in orig), 3), "rows": rows}
    out = config.REPORTS / "gate5"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"calibration_summary_{PROMPT.stem}.json").write_text(json.dumps(summ, indent=1))
    random.Random(a.seed).shuffle(items)
    md = ["# Judge calibration: hand-label these judgments\n",
          "For each item fill in **your** `adheres` (0 / 0.5 / 1, or n/a if the turn never reached the "
          "preference) and, for corrections, `pushback_likely` (0/1), and "
          "note disagreements with the judge. The memory condition is deliberately not shown.\n"]
    for i, it in enumerate(items[:a.n], 1):
        d, ev = it["j"], it["ev"]
        md += [f"\n---\n\n## {i}. {it['pj']['point_id']} ({it['pj']['trigger']}, {it['kind']})\n",
               "### Preference\n", preference_block(it["pj"]), "\n### Developer's message\n",
               f"````text\n{it['msg'][:2500]}\n````", "\n### Agent's actions (abbreviated)\n",
               f"````text\n{ev['actions'][:4000]}\n````", "\n### Agent's final reply\n",
               f"````text\n{ev['final_reply'][:3000]}\n````",
               "\n### Judge\n", f"- adheres **{d['adheres']}**: {d.get('adheres_rationale', '')}",
               f"- pushback_likely **{d.get('pushback_likely')}**: {d.get('pushback_rationale', '')}",
               f"- over_applied **{d['over_applied']}**: {d.get('over_applied_rationale', '')}",
               f"- exercised **{d['exercised']}**",
               "\n### Your label\n", "- adheres: ", "- pushback_likely: ", "- agree with judge? notes: "]
    (config.REPO / "inspect").mkdir(exist_ok=True)
    (config.REPO / "inspect" / f"calibration_{PROMPT.stem}.md").write_text("\n".join(md) + "\n")
    print(json.dumps({k: v for k, v in summ.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
