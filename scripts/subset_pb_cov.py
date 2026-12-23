import json
C=['none','ours','ours_conf','pskills_skill','tellonce_select']
P=json.load(open('reports/eval/pb_cov_all.json'))
rv=json.load(open('reports/eval/replay_validity.json'));rr=json.load(open('reports/eval/rerun_validity.json'));r2=json.load(open('reports/eval/rerun2_validity.json'));ra=json.load(open('reports/eval/reaudit_validity.json'))
rel={x['key'] for x in json.load(open('reports/eval/reliable_trials.json'))}
V={};[V.update(s) for s in (rv,rr,r2)]
slugs=sorted({k.split('__',1)[1] for k in V}|{k.split('__',1)[1] for k in rel})
O={'ok':0,'minor':1,'major':2}
def lvl(v): return 'ok' if v['verdict']=='ok' else ('minor' if v.get('severity')!='major' else 'major')
def st(c,s,mode):
    k=f'{c}__{s}';v=V.get(k)
    if v is None: return 'ok' if k in rel else 'missing'
    if k in ra:
        la,lb=lvl(ra[k]['run1']),lvl(ra[k]['run2'])
        return la if la==lb else (min if mode=='opt' else max)(la,lb,key=O.get)
    return lvl(v)
pb=lambda c,s:(P.get(f'{c}__{s}') or {}).get('pushback_likely')
rc=lambda c,s:(P.get(f'{c}__{s}') or {}).get('retrieved')
out={}
for mode in('pess','opt'):
  for inc,okset in(('strict',('ok',)),('with_minor',('ok','minor'))):
    T=[s for s in slugs if all(st(c,s,mode) in okset for c in C)]
    M=[s for s in T if all(pb(c,s) is not None for c in C)]
    row={'turns':len(T),'matched':len(M)}
    for c in C:
        p=[pb(c,s) for s in T if pb(c,s) is not None]; r=[rc(c,s) for s in T if rc(c,s) is not None]
        row[c]=dict(pb=round(sum(p)/len(p),3) if p else None,cov=len(p),pb_matched=round(sum(pb(c,s) for s in M)/len(M),3) if M else None,
                    recall=round(sum(r)/len(r),3) if r else None)
    out[f'{mode}/{inc}']=row
    print(f"\n== {mode}/{inc}: {len(T)} turns, matched {len(M)}")
    for c in C: x=row[c]; print(f"  {c:16} pushback {x['pb']} (scored {x['cov']}/{len(T)})  matched {x['pb_matched']}  recall {x['recall']}")
json.dump(out,open('reports/eval/subset_pb_cov.json','w'),indent=1)
