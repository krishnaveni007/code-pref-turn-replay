import concurrent.futures as cf, glob, json, sys
from pathlib import Path
sys.path.insert(0, 'scripts')
import check_replay_validity as cv
from check_replay_validity import ROOT, evidence
src = open(ROOT/'scripts/reaudit_validity.py').read()
RUB = src[src.index('RUBRIC = """')+len('RUBRIC = """'):src.index('"""\ncv.PROMPT')]
cv.PROMPT = cv.PROMPT + RUB; cv.MODEL = 'claude-sonnet-5-5'
OUT = ROOT/'reports/eval/inline47_validity.json'
cache = json.load(open(OUT)) if OUT.exists() else {}
todo = []
for d in sorted(glob.glob(str(ROOT/'jobs/eval_inline47/ours_conf_inline__*__a1'))):
    ev = evidence(Path(d), 'ours_conf_inline')
    if ev and f"ours_conf_inline__{ev['slug']}" not in cache: todo.append((f"ours_conf_inline__{ev['slug']}", ev))
print(len(todo), 'to audit', flush=True)
with cf.ThreadPoolExecutor(6) as ex:
    futs = {ex.submit(lambda e: [cv.ask(e), cv.ask(e)], ev): k for k, ev in todo}
    for f in cf.as_completed(futs):
        a, b = f.result(); cache[futs[f]] = {'run1': a, 'run2': b, 'agree': (a['verdict'], a['severity']) == (b['verdict'], b['severity'])}
OUT.write_text(json.dumps(cache, indent=1))
