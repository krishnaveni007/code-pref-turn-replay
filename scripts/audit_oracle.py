"""Validity audit (same two-run Sonnet audit as audit_inline.py) for the oracle-ablation trials in jobs/eval_oracle.
Writes reports/eval/oracle_validity.json  {condition__slug: {run1, run2, agree}}  (cached; only new trials are audited)."""
import concurrent.futures as cf, glob, json, sys
from pathlib import Path
sys.path.insert(0, 'scripts')
import check_replay_validity as cv
from check_replay_validity import ROOT, evidence
src = open(ROOT/'scripts/reaudit_validity.py').read()
RUB = src[src.index('RUBRIC = """')+len('RUBRIC = """'):src.index('"""\ncv.PROMPT')]
cv.PROMPT = cv.PROMPT + RUB; cv.MODEL = 'claude-sonnet-5-5'
OUT = ROOT/'reports/eval/oracle_validity.json'
cache = json.load(open(OUT)) if OUT.exists() else {}
CONDS = ['oracle_prose', 'oracle_codebook', 'oracle_relabel', 'oracle_relabel_note', 'oracle_retrieval',
         'oracle_retrieval_exact', 'oracle_retrieval_exact_gen']
todo = []
for c in CONDS:
    for d in sorted(glob.glob(str(ROOT/f'jobs/eval_oracle/{c}__*__a*'))):
        ev = evidence(Path(d), c)
        if ev and f"{c}__{ev['slug']}" not in cache: todo.append((f"{c}__{ev['slug']}", ev))
print(len(todo), 'to audit', flush=True)
with cf.ThreadPoolExecutor(6) as ex:
    futs = {ex.submit(lambda e: [cv.ask(e), cv.ask(e)], ev): k for k, ev in todo}
    for f in cf.as_completed(futs):
        a, b = f.result(); cache[futs[f]] = {'run1': a, 'run2': b, 'agree': (a['verdict'], a['severity']) == (b['verdict'], b['severity'])}
        OUT.write_text(json.dumps(cache, indent=1))
OUT.write_text(json.dumps(cache, indent=1))
print('done', len(cache))
