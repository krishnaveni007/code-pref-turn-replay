"""Coverage vs pushback, per method, over the matched turns (no plotting dependency: writes an SVG)."""
import json,glob,random,statistics as st
from pathlib import Path
P=json.load(open('reports/eval/pb_cov_all.json'))
p2s={json.load(open(f))['point_id']:Path(f).parts[1] for f in glob.glob('tasks/*/tests/point.json')}
I={}
for l in open('jobs/eval_inline47/run.log'):
    if l.startswith('{"trial"'):
        d=json.loads(l); I[p2s[d['point_id']]]=(d['pushback_likely'],d['memory_recall'])
C=['none','ours','ours_conf','pskills_skill','tellonce_select']
def val(c,s):
    if c=='ours_conf_inline': return I[s]
    x=P[f'{c}__{s}']; return (x['pushback_likely'],x.get('retrieved') if c!='none' else None)
M=[s for s in sorted(I) if I[s][0] is not None and all(P[f'{c}__{s}'].get('pushback_likely') is not None for c in C)]
random.seed(0)
def boot(v):
    m=sorted(st.mean(random.choices(v,k=len(v))) for _ in range(2000)); return st.mean(v),m[50],m[1949]
names={'none':'No memory','ours':'ours','ours_conf':'ours_conf','pskills_skill':'Personalized Skills','tellonce_select':'TellOnce','ours_conf_inline':'ours_conf_inline'}
col={'none':'#7f7f7f','ours':'#1f77b4','ours_conf':'#9467bd','pskills_skill':'#2ca02c','tellonce_select':'#ff7f0e','ours_conf_inline':'#d62728'}
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig,ax=plt.subplots(figsize=(8.5,5.8)); res={}
for c in C+['ours_conf_inline']:
    pbm,pl,ph=boot([val(c,s)[0] for s in M])
    if c=='none':
        ax.axhspan(pl,ph,color=col[c],alpha=.13,zorder=0); ax.axhline(pbm,color=col[c],ls='--',lw=1.3,zorder=1)
        ax.plot([],[],color=col[c],ls='--',label=f'No memory: pushback {pbm:.3f} (no coverage score; band = 95% CI)'); res[c]=(None,pbm); continue
    cvm,cl,ch=boot([val(c,s)[1] for s in M]); res[c]=(cvm,pbm)
    ax.errorbar(cvm,pbm,xerr=[[cvm-cl],[ch-cvm]],yerr=[[pbm-pl],[ph-pbm]],fmt='o',ms=10,color=col[c],mec='white',capsize=3,lw=1.3,zorder=3,label=f'{names[c]}: coverage {cvm:.2f}, pushback {pbm:.3f}')
ax.set_xlabel('Coverage (mean recall score; higher = needed preference delivered more often)')
ax.set_ylabel('Pushback (mean; lower is better)')
ax.set_title(f'Coverage vs pushback, {len(M)} matched turns (mean, 95% bootstrap CI)')
ax.legend(loc='lower right',fontsize=9,framealpha=.95); ax.set_xlim(0.05,0.75); ax.invert_yaxis(); ax.grid(alpha=.25)
ax.text(0.01,0.02,'better = up and to the right',transform=ax.transAxes,fontsize=9,color='#555')
plt.tight_layout(); plt.savefig('reports/eval/figs/coverage_vs_pushback.png',dpi=160)
print(len(M))
