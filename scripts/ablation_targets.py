"""Pick, per correction turn, the verified best history statement (from history_rule_match.json) for the 3-arm ablation.
Second judge pass: does following ONLY that statement lead to what the reference rule asks? full = both passes 1.0."""
import glob, json, pathlib, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "src")
from tre.aux import call_json
R = json.load(open("reports/eval/relabel_eval_points.json")); M = json.load(open("reports/eval/history_rule_match.json"))
meta = {json.load(open(m))["point_id"]: m for m in glob.glob("cache/memory/ours_conf_inline/*/meta.json")}
PROMPT = """A developer pushed back on a coding agent: "{msg}"
Reference (what they wanted): {ref}
An EARLIER statement by the same developer: rule "{rule}"; their words: "{ev}"
If the agent had followed ONLY that earlier statement, would it have done what the reference asks in this situation?
1 = yes, essentially the same instruction; 0.5 = partly (related, but a key part is missing or different); 0 = no.
Answer one JSON object: {{"score": 0 or 0.5 or 1, "why": "<one short sentence>"}}"""
def one(r):
    b = r["best"]
    if not b: return None
    pid = R[r["slug"]]["point_id"]
    cells = json.load(open(pathlib.Path(json.load(open(meta[pid]))["source_build"]) / "cells.json"))
    rec = cell = None
    for k, c in cells.items():
        for x in c["records"]:
            if x["evidence"] == b["ev"] and x["side"] == b["side"] and c["phase"] == b["phase"] and c["dimension"] == b["dim"]:
                rec, cell = x, k
    o, _ = call_json(PROMPT.format(msg=r["msg"], ref=r["ref"], rule=b["rule"] or "(none)", ev=b["ev"][:200]))
    s2 = float(o["score"])
    return dict(point_id=pid, slug=r["slug"], phase=b["phase"], dimension=b["dim"], side=b["side"], evidence=b["ev"], rid=rec["id"] if rec else None,
                cell=cell, judge1=b["score"], judge2=s2, why2=o.get("why"), where=b["where"],
                group="full" if (b["score"] == 1 and s2 == 1) else "partial")
with ThreadPoolExecutor(6) as ex: out = [x for x in ex.map(one, M) if x]
json.dump({x["point_id"]: x for x in out}, open("reports/eval/ablation_targets.json", "w"), indent=1)
import collections
print(len(out), "targets;", dict(collections.Counter(x["group"] for x in out)), "| record not found:", sum(x["rid"] is None for x in out))
print("judge1=1 but judge2<1 (demoted to partial):", [x["slug"][:30] for x in out if x["judge1"] == 1 and x["judge2"] < 1])
print("judge1=0.5 but judge2=1:", [x["slug"][:30] for x in out if x["judge1"] < 1 and x["judge2"] == 1])
