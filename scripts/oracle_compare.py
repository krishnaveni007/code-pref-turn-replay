import json,glob,random,statistics as st
from pathlib import Path
P=json.load(open('reports/eval/pb_cov_all.json'))
p2s={json.load(open(f))['point_id']:Path(f).parts[1] for f in glob.glob('tasks/*/tests/point.json')}
def load(log,conds=None):
    out={}
    for l in open(log):
        if l.startswith('{"trial"') and '"point_id"' in l:
            d=json.loads(l); out[p2s[d['point_id']]]=(d['pushback_likely'],d['memory_recall'])
    return out
I=load('jobs/eval_inline47/run.log'); O={'oracle_prose':load('jobs/eval_oracle/run_oracle_prose.log'),
 'oracle_codebook':{**load('jobs/eval_oracle/run_oracle_codebook.log'),**load('jobs/eval_oracle/run_codebook_retry.log')}}
slugs=open('jobs/eval_oracle/slugs.txt').read().split()
ok=lambda v:v is not None and v>=0
f={'none':lambda s:P[f'none__{s}']['pushback_likely'],'ours_conf_inline':lambda s:I[s][0],'oracle_codebook':lambda s:O['oracle_codebook'][s][0],'oracle_prose':lambda s:O['oracle_prose'][s][0]}
S=[s for s in slugs if all(ok(f[n](s)) for n in f)]
print(len(S),'of',len(slugs),'correction turns scored in all 4 arms')
random.seed(1)
def ci(d):
    m=sorted(st.mean(random.choices(d,k=len(d))) for _ in range(5000)); return m[125],m[4874]
print(f"{'arm':18}{'pushback':>9}  {'coverage':>8}")
for n in f: print(f"{n:18}{st.mean(f[n](s) for s in S):9.3f}  "+('-' if n=='none' else f"{st.mean((I if n=='ours_conf_inline' else O[n])[s][1] for s in S if ok((I if n=='ours_conf_inline' else O[n])[s][1])):.3f}"))
for a,b in (('oracle_prose','none'),('oracle_codebook','none'),('ours_conf_inline','none'),('oracle_prose','oracle_codebook'),('oracle_prose','ours_conf_inline')):
    d=[f[a](s)-f[b](s) for s in S]; lo,hi=ci(d)
    print(f"{a} - {b}: {st.mean(d):+.3f} [{lo:+.3f},{hi:+.3f}]  better {sum(x<-1e-9 for x in d)} worse {sum(x>1e-9 for x in d)} tie {sum(abs(x)<1e-9 for x in d)}")
# where prose helps but codebook does not
print('\nturns where prose << codebook (gap >= 0.4):')
R=json.load(open('reports/eval/pb_cov_all.json'))
for s in S:
    if f['oracle_codebook'](s)-f['oracle_prose'](s)>=0.4:
        need=json.load(open('rubrics/'+json.load(open(f'tasks/{s}/tests/point.json'))['point_id'].replace('::','_').replace('swechat_','swechat_')+'.json')) if False else None
        print(f"  {s[:45]:45} none {f['none'](s):.2f} codebook {f['oracle_codebook'](s):.2f} (cov {O['oracle_codebook'][s][1]}) prose {f['oracle_prose'](s):.2f}")
json.dump(S,open('jobs/eval_oracle/scored_turns.json','w'))
