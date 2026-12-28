"""Relabel the correction statements of the eval points with the PIPELINE's labeler (ours_extract_v1, Sonnet: phase /
object / dimension / side + condition, trigger and the one-sentence `rule`), instead of the pool's Gemini labels.
No cache write (the correction is after the cutoff; it must never enter a user's history cache).
  .venv/bin/python scripts/relabel_eval_points.py   ->  reports/eval/relabel_eval_points.json"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tre.builders import ours_label as ol  # noqa: E402
from tre.data import load_turns  # noqa: E402

slugs = (ROOT / "jobs/eval_oracle/slugs.txt").read_text().split()
out = {}
for s in slugs:
    p = json.loads((ROOT / "tasks" / s / "tests/point.json").read_text())
    point_id = p["point_id"]; sess = point_id.split("::")[1]
    turns = [t for t in load_turns([p["user_id"]]) if t.session_id == sess]
    msgs = {m.turn_id: m for m in ol.messages(turns)}
    tid = None
    for cand in msgs:
        if msgs[cand].text.strip()[:60] == (p.get("next_user_message") or p["content"]).strip()[:60]:
            tid = cand
    if tid is None:
        out[s] = {"error": "statement turn not found", "pool": p["labels"]}; print("no turn", s); continue
    rows, usage = ol._label_batch([msgs[tid]], ol.codebook_text())
    r = rows[0]
    out[s] = {"point_id": point_id, "turn_id": tid, "message": msgs[tid].text[:600], "prev_reply": msgs[tid].prev_reply,
              "pool": p["labels"], "pipeline": r["statements"], "dropped": r["dropped"], "cost": round(usage.cost_usd, 4)}
    print(s[:42], "pool", [(l["dimension"], l["side"]) for l in p["labels"]], "| pipeline", [(l["dimension"], l["side"]) for l in r["statements"]], flush=True)
(ROOT / "reports/eval/relabel_eval_points.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
