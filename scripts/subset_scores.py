import json,sqlite3,glob,collections,statistics as st
from pathlib import Path
R=Path('.')
C=['none','ours','ours_conf','pskills_skill','tellonce_select']
# slug <-> point_id
p2s={}
for f in glob.glob('tasks/*/tests/point.json'):
    p2s[json.load(open(f))['point_id']]=Path(f).parts[1]
# latest judged value per (cond, slug, metric); precedence by ledger order
S={}
for led,conds in (('ledger',C),('rerun',C),('rerun2',[c for c in C if c!='none'])):
    con=sqlite3.connect(f'ledger/{led}.sqlite')
    for cond,pid,met,val,ts in con.execute("select condition,point_id,metric,value,ts from rows where metric in ('adheres','pushback_likely','exercised') and status in ('ok','OK') or (metric in ('adheres','pushback_likely','exercised') and status is null)"):
        if cond in conds and pid in p2s: 
            k=(cond,p2s[pid],met)
            if k not in S or ts>=S[k][1]: S[k]=(val,ts)
print(len(S))
rv=json.load(open('reports/eval/replay_validity.json'));rr=json.load(open('reports/eval/rerun_validity.json'));r2=json.load(open('reports/eval/rerun2_validity.json'));ra=json.load(open('reports/eval/reaudit_validity.json'))
rel={x['key'] for x in json.load(open('reports/eval/reliable_trials.json'))}
V={};[V.update(s) for s in (rv,rr,r2)]
for c in ('pskills_skill','tellonce_select'): V.pop(c+'__suhaanthayyil__27642e0f__t83__s4762',None)
slugs=sorted({k.split('__',1)[1] for k in V}|{k.split('__',1)[1] for k in rel})
def lvl(v): return 'ok' if v['verdict']=='ok' else ('minor' if v.get('severity')!='major' else 'major')
O={'ok':0,'minor':1,'major':2}
def st_(c,s,mode):
    k=f'{c}__{s}';v=V.get(k)
    if v is None: return 'ok' if k in rel else 'missing'
    if k in ra:
        la,lb=lvl(ra[k]['run1']),lvl(ra[k]['run2'])
        if la!=lb: return (min if mode=='opt' else max)(la,lb,key=O.get)
        return la
    return lvl(v)
def get(c,s,m):
    v=S.get((c,s,m)); 
    return None if v is None or v[0] is None or v[0]<0 else v[0]
out={}
for mode in ('pess','opt'):
  for inc in ('strict','with_minor'):
    ok={'strict':('ok',),'with_minor':('ok','minor')}[inc]
    T=[s for s in slugs if all(st_(c,s,mode) in ok for c in C)]
    row={'turns':len(T)}
    for c in C:
        a=[get(c,s,'adheres') for s in T]; p=[get(c,s,'pushback_likely') for s in T]
        a=[x for x in a if x is not None]; p=[x for x in p if x is not None]
        row[c]=dict(adh=round(sum(a)/len(a),3) if a else None,adh_n=len(a),pb=round(sum(p)/len(p),3) if p else None,pb_n=len(p))
    # matched: turns with both scores in all 5
    M=[s for s in T if all(get(c,s,'adheres') is not None and get(c,s,'pushback_likely') is not None for c in C)]
    row['matched']=len(M)
    for c in C:
        row[c]['pb_matched']=round(sum(get(c,s,'pushback_likely') for s in M)/len(M),3) if M else None
        row[c]['adh_matched']=round(sum(get(c,s,'adheres') for s in M)/len(M),3) if M else None
    out[f'{mode}/{inc}']=row
json.dump(out,open('reports/eval/subset_scores.json','w'),indent=1)
for k,r in out.items():
    print(f"\n== {k}: {r['turns']} turns, matched {r['matched']}")
    print(f"{'method':16}{'adh(n)':>12}{'pushback(n)':>14}{'adh matched':>13}{'pb matched':>12}")
    for c in C:
        x=r[c]; print(f"{c:16}{str(x['adh'])+'('+str(x['adh_n'])+')':>12}{str(x['pb'])+'('+str(x['pb_n'])+')':>14}{str(x['adh_matched']):>13}{str(x['pb_matched']):>12}")
