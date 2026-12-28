"""For each correction turn: does the user's pre-cutoff history (all phases, all dimensions) contain a statement/rule close to
the relabel rule? Sonnet judge over every history record; reports where the best match sits."""
import glob, json, pathlib, sys, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "src")
from tre.aux import call_json
from tre.judge import rubric as rb
R = json.load(open("reports/eval/relabel_eval_points.json")); slugs = open("jobs/eval_oracle/slugs.txt").read().split()
meta = {json.load(open(m))["point_id"]: m for m in glob.glob("cache/memory/ours_conf_inline/*/meta.json")}
PROMPT = """A developer pushed back on a coding agent: "{msg}"
What this developer wanted (reference rule): {ref}
{need}
Below are statements the SAME developer made EARLIER, each with a short id, the rule written for it, and their words.
Which earlier statements, if the agent had followed ONLY that statement, would have led it to do what the reference rule asks in this situation? Be strict: the instruction itself must match (same behaviour, same thing it applies to), not just the same topic or category.
Answer one JSON object: {{"matches": [{{"id": "<id>", "score": 1 or 0.5, "why": "<one short sentence>"}}]}} with at most 3 matches, best first; score 1 = essentially the same instruction, 0.5 = partly. Empty list if none.

EARLIER STATEMENTS
{cands}"""
def run(s):
    v = R[s]; pid = v["point_id"]; rub = json.load(open(rb.rubric_path(pid)))
    cells = json.load(open(pathlib.Path(json.load(open(meta[pid]))["source_build"]) / "cells.json"))
    cand, info, seen = [], {}, set()
    for k, c in cells.items():
        for r in c["records"]:
            key = (r["evidence"], r["side"], c["dimension"])
            if key in seen: continue
            seen.add(key); i = f"r{len(info)}"
            info[i] = dict(phase=c["phase"], dim=c["dimension"], side=r["side"], tier=(c.get("score") or {}).get("tier", "medium"), winning=True if c["specific"] else (c["score"]["side"] == r["side"]),
                           specific=c["specific"], rule=r.get("rule"), ev=r["evidence"])
            cand.append(f'{i}: rule: {r.get("rule") or "(none)"} | words: "{r["evidence"][:160]}"')
    ref = " ".join(x.get("rule") or "" for x in v["pipeline"]).strip() or rub["memory_needed"]
    o, _ = call_json(PROMPT.format(msg=v["message"][:500], ref=ref, need=("Why it was needed: " + rub["memory_needed"]) if v["pipeline"] else "", cands="\n".join(cand)))
    ms = [m for m in (o.get("matches") or []) if m.get("id") in info]
    best = max(ms, key=lambda m: float(m["score"]), default=None)
    tgt = [(x["phase"], x["dimension"], x["side"]) for x in v["pipeline"]]
    res = dict(slug=s, n_hist=len(info), ref=ref, msg=v["message"][:200], target=tgt, best=None)
    if best:
        b = info[best["id"]]; sc = float(best["score"])
        where = "none"
        if tgt:
            tp, td, ts = tgt[0]
            where = ("same phase+dimension" if (b["phase"], b["dim"]) in {(p, d) for p, d, _ in tgt} else
                     "same dimension, other phase" if b["dim"] in {d for _, d, _ in tgt} else "different dimension")
        else:
            where = "pushback unlabeled"
        res["best"] = dict(score=sc, where=where, why=best.get("why"), **b, shown_in_inline=(b["tier"] != "low" and b["winning"]))
    return res
with ThreadPoolExecutor(6) as ex: rows = list(ex.map(run, slugs))
json.dump(rows, open("reports/eval/history_rule_match.json", "w"), indent=1)
C = collections.Counter(); 
for r in rows:
    b = r["best"]; C[("none" if not b else ("full" if b["score"] == 1 else "partial"))] += 1
print(len(rows), "turns:", dict(C))
W = collections.Counter((r["best"]["where"], r["best"]["score"]) for r in rows if r["best"])
for k, n in sorted(W.items()): print(" ", k, n)
sh = sum(1 for r in rows if r["best"] and r["best"]["score"] == 1 and r["best"]["shown_in_inline"]); print("full matches that the real inline memory would show (tier not low, winning side):", sh)
print()
for r in rows:
    b = r["best"]
    print(f"{r['slug'][:36]:36} {'-' if not b else str(b['score'])+' '+b['where']+' ['+b['dim']+'/'+b['side']+', '+b['phase']+', tier '+b['tier']+('' if b['winning'] else ', LOSING side')+']'}")
