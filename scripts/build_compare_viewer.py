#!/usr/bin/env python3
"""Pick turns that replayed reliably in all baselines and compare the baselines side by side.

Group A: turns where `ours` got no pushback (pushback_likely=0); group B: turns where `ours` got pushback (=1).
Reliable = Haiku verdict `ok` (reports/eval/replay_validity.json) for every condition's attempt-1 trial, and every
condition has a 0/1 pushback score. Output: reports/eval/compare_viewer.html
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_sample_viewer import CONDITIONS, ROOT, TEMPLATE as _T, load_trial  # noqa: E402

VALID = ROOT / "reports/eval/replay_validity.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--ref", default="ours")
    ap.add_argument("--min-ok", type=int, default=3, help="min conditions (of 5) whose replay Haiku judged ok; ref must be ok")
    ap.add_argument("--extra", type=int, default=0, help="extra turns on top of --n per group, from a looser reliability bar")
    ap.add_argument("--extra-min-ok", type=int, default=2)
    ap.add_argument("--out", default=str(ROOT / "reports/eval/compare_viewer.html"))
    a = ap.parse_args()
    valid = json.load(open(VALID))
    # condition names may contain "_" but never "__", so split on first "__" is safe
    per = {}
    for k, v in valid.items():
        c, s = k.split("__", 1)
        per.setdefault(s, {})[c] = v
    def build(min_ok):
        ok = [s for s, d in per.items() if set(d) >= set(CONDITIONS) and d[a.ref]["verdict"] == "ok"
              and sum(d[c]["verdict"] == "ok" for c in CONDITIONS) >= min_ok]
        trials = {}
        for s in ok:
            t = {}
            for c in CONDITIONS:
                x = load_trial(next(iter((ROOT / "jobs/eval").glob(f"{c}__{s}__a1"))), c)
                if x is None or (c == a.ref and (x["reward"].get("pushback_likely", -1) == -1 or not x["reward"].get("exercised"))):
                    t = None
                    break
                t[c] = x
            if t:
                trials[s] = t
        return trials

    def pools(trials):
        return {val: sorted(s for s, t in trials.items() if t[a.ref]["reward"]["pushback_likely"] == val) for val in (0, 1)}

    def entry(label, s, trials):
        return {"group": label, "slug": s, "trials": trials[s], "validity": {c: per[s][c] for c in CONDITIONS}}

    LABEL = {0: "No pushback (ours)", 1: "Pushback (ours)"}
    rng = random.Random(a.seed)
    trials = build(a.min_ok)
    pl = pools(trials)
    print({LABEL[k]: len(v) for k, v in pl.items()}, f"candidates (>= {a.min_ok}/5 replayed ok)")
    groups, used = [], set()
    for val in (0, 1):
        for s in rng.sample(pl[val], min(a.n, len(pl[val]))):
            groups.append(entry(LABEL[val], s, trials))
            used.add(s)
            groups[-1]["slug"] = s
    if a.extra:
        # extra turns: looser reliability bar (>= extra_min_ok of 5), not already shown; fill the no-pushback side first
        trials2 = build(a.extra_min_ok)
        pl2 = {v: [s for s in ss if s not in used] for v, ss in pools(trials2).items()}
        print({LABEL[k]: len(v) for k, v in pl2.items()}, f"extra candidates (>= {a.extra_min_ok}/5 replayed ok)")
        take0 = min(len(pl2[0]), a.extra // 2)
        take1 = min(len(pl2[1]), a.extra - take0)
        take0 = min(len(pl2[0]), a.extra - take1)
        for val, k in ((0, take0), (1, take1)):
            for s in rng.sample(pl2[val], k):
                groups.append(entry(LABEL[val], s, trials2))
    groups.sort(key=lambda g: g["group"] != LABEL[0])  # stable: keeps primary-before-extra order within each group
    html = TEMPLATE.replace("/*DATA*/", json.dumps({"conditions": CONDITIONS, "turns": groups}).replace("</", "<\\/"))
    Path(a.out).write_text(html)
    print("wrote", a.out, len(groups), "turns")


TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Baseline comparison per turn</title>
<style>
:root{--bg:#f6f7f9;--bd:#d9dde3;--mut:#5b6572;--acc:#2f5fd0}
*{box-sizing:border-box}body{margin:0;font:13.5px/1.5 -apple-system,Segoe UI,sans-serif;background:var(--bg);color:#1c2229;display:flex;height:100vh}
#side{width:270px;overflow:auto;background:#fff;border-right:1px solid var(--bd);flex:none}
#side h4{margin:12px 12px 4px;font-size:12px;text-transform:uppercase;color:var(--mut)}
.item{padding:6px 12px;cursor:pointer;border-left:3px solid transparent;font-size:12.5px}
.item:hover{background:#eef2fb}.item.on{background:#e3ebfb;border-left-color:var(--acc)}
.item small{color:var(--mut);display:block}
#main{flex:1;overflow:auto;padding:16px 20px;min-width:0}
.card{background:#fff;border:1px solid var(--bd);border-radius:8px;margin:0 0 14px;padding:12px 16px}
.card h3{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}
.user{border-left:4px solid var(--acc)}.msg{white-space:pre-wrap;word-break:break-word}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:12px/1.4 ui-monospace,Menlo,monospace;background:#f3f4f6;padding:8px;border-radius:6px;max-height:320px;overflow:auto}
.grid{display:grid;grid-template-columns:repeat(5,minmax(260px,1fr));gap:10px;overflow-x:auto}
.col{background:#fff;border:1px solid var(--bd);border-radius:8px;padding:10px 12px;min-width:0}
.col h3{margin:0 0 6px;font-size:14px}.sec{margin:8px 0}.sec>b{display:block;font-size:11px;text-transform:uppercase;color:var(--mut);margin-bottom:2px}
.pb{display:inline-block;padding:0 6px;border-radius:8px;font-size:11px;font-weight:600;margin-right:4px}
.pb1{background:#fde0e0;color:#a11}.pb0{background:#dff3e2;color:#175c2a}.pbn{background:#eee;color:#555}
.tag{display:inline-block;background:#eef1f6;border-radius:4px;padding:0 6px;margin:1px 3px 1px 0;font-size:12px}
details{margin:4px 0}summary{cursor:pointer;color:#33404f}.empty{color:var(--mut);font-style:italic}
.tool{border-left:3px solid #c9d0da;padding-left:6px;margin:4px 0;font-size:12px}.tool.err summary{color:#a11}
.fin{max-height:300px;overflow:auto;border-left:3px solid #1f8a4c;padding-left:8px}
</style></head><body><div id="side"></div><div id="main"></div>
<script>
const D=/*DATA*/;let cur=0;
const esc=s=>String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const pbC=v=>v===1?'pb1':v===0?'pb0':'pbn',pbT=v=>v===1?'pushback':v===0?'no pushback':'n/a',adh=v=>v==null||v<0?'n/a':v;
function side(){let h='',l='';D.turns.forEach((t,i)=>{if(t.group!==l){h+=`<h4>${t.group}</h4>`;l=t.group}
 const f=Object.values(t.trials)[0];
 h+=`<div class="item ${i===cur?'on':''}" onclick="cur=${i};render()">${esc(f.point.user_id)} · ${esc(t.slug.split('__').slice(1,3).join('/'))}<small>${D.conditions.map(c=>t.trials[c].reward.pushback_likely).join(' ')} (pushback by cond)</small></div>`});
 document.getElementById('side').innerHTML=h}
function tool(x){const i=x.input.command||x.input.file_path||x.input.skill||JSON.stringify(x.input);
 return `<details class="tool ${x.error?'err':''}"><summary><b>${esc(x.name)}</b> ${esc(String(i).slice(0,80))}</summary><pre>${esc(x.result)}</pre></details>`}
function render(){side();const t=D.turns[cur],f=t.trials[D.conditions[0]],p=f.point;
 const labels=(p.labels||[]).map(l=>`<span class="tag">${esc(l.dimension)}: ${esc(l.side)}</span>`).join('');
 const cols=D.conditions.map(c=>{const x=t.trials[c],r=x.reward,j=x.judgment,v=t.validity[c];
  const mem=x.memory.length?x.memory.map(m=>`<details><summary>${esc(m.kind)} — ${esc(m.title.slice(0,50))}</summary><pre>${esc(m.body.slice(0,8000))}</pre></details>`).join(''):`<span class="empty">none ${c==='none'?'(baseline)':'(loaded '+r.memory_loaded+', opened '+r.memory_notes_opened+')'}</span>`;
  const tl=x.timeline.filter(y=>y.k==='tool').map(tool).join('')||'<span class="empty">no tool calls</span>';
  return `<div class="col" style="${v.verdict==='ok'?'':'border-color:#d33;background:#fff6f6'}"><h3>${c}${v.verdict==='ok'?'':' <span class="pb pb1">replay unreliable</span>'}</h3>
  <div><span class="pb ${pbC(r.pushback_likely)}">${pbT(r.pushback_likely)}</span> adheres <b>${adh(r.adheres)}</b> · over-applied ${r.over_applied}</div>
  <div class="sec"><b>Memory read / injected</b>${mem}</div>
  <div class="sec"><b>Tool calls (${x.timeline.filter(y=>y.k==='tool').length})</b><details><summary>show</summary>${tl}</details></div>
  <div class="sec"><b>Agent response</b><div class="fin msg">${esc(x.final)}</div></div>
  <div class="sec"><b>Pushback rationale</b><div class="msg">${esc(j.pushback_rationale||'—')}</div></div>
  <div class="sec"><b>Adherence rationale</b><div class="msg">${esc(j.adheres_rationale||'—')}</div></div>
  <div class="sec"><b>Replay check (Haiku)</b><div>${esc(v.verdict)} / ${esc(v.severity)} — ${esc(v.reason)}</div></div></div>`}).join('');
 document.getElementById('main').innerHTML=`<div class="card user"><h3>${esc(t.group)} · ${esc(f.point.user_id)} · ${esc(t.slug)}</h3>
 <b>User turn (what the agent saw)</b><div class="msg">${esc(f.instruction)}</div>
 <details><summary>Hidden: original message, correction target &amp; preference labels</summary><pre>${esc(p.content)}</pre>${p.corrects?`<div style="margin-top:4px"><b>Corrects:</b> ${esc(p.corrects)}</div>`:''}<div style="margin-top:4px">${labels}</div></details></div>
 <div class="grid">${cols}</div>`;document.getElementById('main').scrollTop=0}
render();
</script></body></html>"""

if __name__ == "__main__":
    main()
