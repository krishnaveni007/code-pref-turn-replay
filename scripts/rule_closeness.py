"""Is the history rule (original vs generalized) closer to the relabel rule? lexical + Sonnet judge, exact-category turns."""
import glob, json, re, statistics as st, sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "src")
from tre.aux import call_json
R = json.load(open("reports/eval/relabel_eval_points.json")); cat = json.load(open("jobs/eval_oracle/history_match_category.json"))
def mem(c, pid):
    for m in glob.glob(f"cache/memory/{c}/*/meta.json"):
        if json.load(open(m))["point_id"] == pid: return open(m.replace("meta.json", "memory/MEMORY.md")).read()
def rules(txt, phase, dim):
    out, ph = [], None
    for l in txt.splitlines():
        if l.startswith("## "): ph = l[3:].strip()
        elif ph == phase and l.startswith("- **") and f"**{dim}**" in l:
            out.append(re.split(r"\[(?:high|medium)\]\. ", l, 1)[-1].split(" Said ")[0].strip())
    return out
W = lambda t: set(re.findall(r"[a-z]{4,}", t.lower()))
rows = []
for s, c in cat.items():
    if not c.startswith("exact"): continue
    v = R[s]; t = next(x for x in v["pipeline"] if x["dimension"] != "Specific rule"); pid = v["point_id"]
    ref = rules(mem("oracle_relabel", pid), t["phase"], t["dimension"]); orig = rules(mem("oracle_retrieval_exact", pid), t["phase"], t["dimension"])
    gen = rules(mem("oracle_retrieval_gen", pid), t["phase"], t["dimension"])
    if ref and orig and gen: rows.append(dict(slug=s, msg=v["message"], ref=" ".join(ref), orig=" ".join(orig), gen=" ".join(gen)))
def lex(a, b): A, B = W(a), W(b); return len(A & B) / max(1, len(A | B))
PROMPT = """A developer pushed back on a coding agent: "{msg}"
Reference rule (what the developer wanted): {ref}
Candidate rule (from memory): {cand}
If an agent followed ONLY the candidate rule, would it do what the reference rule asks for in this situation?
1 = yes, essentially the same instruction; 0.5 = partly (related but missing a key part, or adds a different emphasis); 0 = no, a different instruction.
Answer one JSON object: {{"score": 0 or 0.5 or 1, "why": "<one short sentence>"}}"""
def judge(a):
    r, k = a; o, _ = call_json(PROMPT.format(msg=r["msg"][:500], ref=r["ref"], cand=r[k])); return float(o["score"]), o.get("why", "")
with ThreadPoolExecutor(6) as ex:
    res = list(ex.map(judge, [(r, k) for r in rows for k in ("orig", "gen")]))
for i, r in enumerate(rows):
    r["j_orig"], r["why_orig"] = res[2*i]; r["j_gen"], r["why_gen"] = res[2*i+1]
    r["lex_orig"], r["lex_gen"] = lex(r["ref"], r["orig"]), lex(r["ref"], r["gen"])
json.dump(rows, open("reports/eval/rule_closeness.json", "w"), indent=1)
n = len(rows); m = st.mean
print(n, "turns")
print(f"judge match to relabel rule: original {m(r['j_orig'] for r in rows):.3f}  generalized {m(r['j_gen'] for r in rows):.3f}")
print(f"lexical overlap (Jaccard):   original {m(r['lex_orig'] for r in rows):.3f}  generalized {m(r['lex_gen'] for r in rows):.3f}")
for k in ("j", "lex"):
    d = [r[f"{k}_gen"] - r[f"{k}_orig"] for r in rows]; print(k, "gen better", sum(x > 1e-9 for x in d), "worse", sum(x < -1e-9 for x in d), "tie", sum(abs(x) < 1e-9 for x in d))
print()
for r in rows: print(f"{r['slug'][:38]:38} orig {r['j_orig']:.1f}  gen {r['j_gen']:.1f}")
