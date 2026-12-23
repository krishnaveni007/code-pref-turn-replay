#!/usr/bin/env python3
"""HTML viewer of every valid turn (reliable replay), one tab per method, with the rubric-based judge output:
pushback score + per-criterion verdicts, preference-coverage score + rationale, adherence, over-application.

    python scripts/build_reliable_viewer.py [--out reports/eval/valid_turns_viewer.html]
Needs reports/eval/reliable_trials.json (scripts/rejudge_reliable.py) and the judged trials under jobs/.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_sample_viewer as sv  # noqa: E402
from tre.judge import rubric as rb  # noqa: E402

CONDS = ["none", "ours", "ours_conf", "pskills_skill", "tellonce_select"]
NAMES = {"none": "No memory", "ours": "ours (w/o tiers)", "ours_conf": "ours_conf (full)",
         "pskills_skill": "Personalized Skills", "tellonce_select": "TellOnce"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports/eval/valid_turns_viewer.html"))
    a = ap.parse_args()
    out, rubrics = [], {}
    for r in json.loads((ROOT / "reports/eval/reliable_trials.json").read_text()):
        t = sv.load_trial(r["dir"], r["condition"])
        if t is None:
            print("skip", r["key"])
            continue
        pid = t["judgment"].get("point_id") or t["point"].get("point_id")
        rp = rb.rubric_path(t["point"]["point_id"])
        if t["point"]["point_id"] not in rubrics and rp.exists():
            x = json.loads(rp.read_text())
            rubrics[t["point"]["point_id"]] = {k: x.get(k) for k in
                ("why_pushback", "criteria", "acceptable_alternatives", "memory_needed")}
        t["source"] = r["source"]
        out.append(t)
    html = TEMPLATE.replace("/*DATA*/", json.dumps(out).replace("</", "<\\/")) \
                   .replace("/*RUBRICS*/", json.dumps(rubrics).replace("</", "<\\/")) \
                   .replace("/*NAMES*/", json.dumps(NAMES)).replace("/*CONDS*/", json.dumps(CONDS))
    Path(a.out).write_text(html)
    print("wrote", a.out, len(out), "trials", len(rubrics), "rubrics")


TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Valid turns by method</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--bd:#d9dde3;--mut:#5b6572;--acc:#2f5fd0}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,Segoe UI,sans-serif;background:var(--bg);color:#1c2229;height:100vh;display:flex;flex-direction:column}
#tabs{display:flex;background:#fff;border-bottom:1px solid var(--bd);flex:none}
.tab{padding:10px 18px;cursor:pointer;border-bottom:3px solid transparent;font-weight:500}
.tab small{color:var(--mut);font-weight:400;margin-left:6px}.tab.on{border-bottom-color:var(--acc);color:var(--acc)}
#body{display:flex;flex:1;min-height:0}
#side{width:310px;overflow:auto;background:#fff;border-right:1px solid var(--bd);flex:none}
.item{padding:6px 12px;cursor:pointer;border-left:3px solid transparent;font-size:12.5px}
.item:hover{background:#eef2fb}.item.on{background:#e3ebfb;border-left-color:var(--acc)}
.item small{color:var(--mut);display:block}
.pill{display:inline-block;padding:0 6px;border-radius:8px;font-size:11px;font-weight:600;margin-left:4px;background:#eee;color:#444}
.good{background:#dff3e2;color:#175c2a}.bad{background:#fde0e0;color:#a11}.mid{background:#fbefcf;color:#7a5a00}
#main{flex:1;overflow:auto;padding:18px 24px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:8px;margin:0 0 14px;padding:12px 16px}
.card h3{margin:0 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:12.5px/1.45 ui-monospace,Menlo,monospace;background:#f3f4f6;padding:8px;border-radius:6px;max-height:420px;overflow:auto}
.user{border-left:4px solid var(--acc)}.msg{white-space:pre-wrap}
.kv{display:grid;grid-template-columns:170px 1fr;gap:4px 10px}.kv b{color:var(--mut);font-weight:500}
details{margin:6px 0}summary{cursor:pointer;color:#33404f}
.tag{display:inline-block;background:#eef1f6;border-radius:4px;padding:0 6px;margin:1px 3px 1px 0;font-size:12px}
.tool{border-left:3px solid #c9d0da;padding-left:8px;margin:6px 0}.tool.err summary{color:#a11}
.final{border-left:4px solid #1f8a4c}.judge{border-left:4px solid #b8741a}
.rat{margin:6px 0 10px}.rat b{display:block;font-size:12px;color:var(--mut)}
.empty{color:var(--mut);font-style:italic}
table{border-collapse:collapse;width:100%;font-size:12.5px}td,th{border:1px solid var(--bd);padding:4px 6px;vertical-align:top;text-align:left}
th{background:#f3f4f6}.score{font-size:18px;font-weight:700}
.scores{display:flex;gap:28px;flex-wrap:wrap;margin-bottom:8px}.scores div small{display:block;color:var(--mut)}
</style></head><body>
<div id="tabs"></div><div id="body"><div id="side"></div><div id="main"></div></div>
<script>
const DATA=/*DATA*/, RUB=/*RUBRICS*/, NAMES=/*NAMES*/, CONDS=/*CONDS*/;
const esc=s=>String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const f=v=>v==null||v<0?'n/a':(Math.round(v*100)/100);
const pbCls=v=>v==null||v<0?'':v<=.34?'good':v>=.67?'bad':'mid';
const covCls=v=>v==null||v<0?'':v>=1?'good':v>0?'mid':'bad';
const adhCls=v=>v==null||v<0?'':v>=1?'good':v>0?'mid':'bad';
const vCls=v=>v==='met'?'good':v==='unmet'?'bad':'';
let cond=CONDS[0],cur=0;
const rows=()=>DATA.filter(t=>t.condition===cond);
function tabs(){document.getElementById('tabs').innerHTML=CONDS.map(c=>`<div class="tab ${c===cond?'on':''}" onclick="cond='${c}';cur=0;render()">${NAMES[c]}<small>${DATA.filter(t=>t.condition===c).length}</small></div>`).join('')}
function side(){document.getElementById('side').innerHTML=rows().map((t,i)=>{const r=t.reward;
 return `<div class="item ${i===cur?'on':''}" onclick="cur=${i};render()">${esc(t.point.user_id)} · ${esc(t.slug.split('__').slice(1).join('/'))}
 <small>${esc(t.point.trigger)} · <span class="pill ${pbCls(r.pushback_likely)}">pushback ${f(r.pushback_likely)}</span>${cond!=='none'?`<span class="pill ${covCls(r.memory_recall)}">coverage ${f(r.memory_recall)}</span>`:''}<span class="pill ${adhCls(r.adheres)}">adh ${f(r.adheres)}</span></small></div>`}).join('')}
function tool(x){const inp=x.input.command||x.input.file_path||x.input.skill||JSON.stringify(x.input);
 return `<details class="tool ${x.error?'err':''}"><summary><b>${esc(x.name)}</b> ${esc(String(inp).slice(0,140))}</summary><pre>${esc(JSON.stringify(x.input,null,1))}</pre><div class="empty">result${x.error?' (error)':''}:</div><pre>${esc(x.result.slice(0,6000))}</pre></details>`}
function rubric(t){const rub=RUB[t.point.point_id],j=t.judgment;if(!rub)return '<div class="empty">No rubric file.</div>';
 const ver={};(j.pushback_verdicts||[]).forEach(v=>ver[v.id]=v);
 const rowsH=(rub.criteria||[]).map(c=>{const v=ver[c.id]||{};return `<tr><td>${esc(c.id)}</td><td>${esc(c.kind)}${c.required?' · <b>required</b>':' · optional'}</td><td>${esc(c.text)}</td><td><span class="pill ${vCls(v.verdict)}">${esc(v.verdict||'—')}</span></td><td>${esc(v.evidence||'')}</td></tr>`}).join('');
 return `<div class="rat"><b>Why the developer pushed back / the preference at stake</b>${esc(rub.why_pushback)}</div>
 <div class="rat"><b>Knowledge needed (memory_needed)</b>${esc(rub.memory_needed)}</div>
 <table><tr><th>id</th><th>kind</th><th>criterion</th><th>verdict</th><th>evidence</th></tr>${rowsH}</table>
 ${(rub.acceptable_alternatives||[]).length?`<details><summary>Acceptable alternatives</summary>${rub.acceptable_alternatives.map(a=>`<div>• ${esc(a)}</div>`).join('')}</details>`:''}`}
function render(){tabs();side();const R=rows();const t=R[cur];const m=document.getElementById('main');
 if(!t){m.innerHTML='<div class="empty">No valid turns.</div>';return}
 const p=t.point,j=t.judgment,r=t.reward,b=j.pushback_breakdown||{},rec=j.recall;
 const labels=(p.labels||[]).map(l=>`<span class="tag">${esc(l.object)} / ${esc(l.dimension)}: ${esc(l.side)}</span>`).join('');
 const mem=t.memory.length?t.memory.map(x=>`<details><summary><b>${esc(x.kind)}</b> — ${esc(x.title.slice(0,160))}</summary><pre>${esc(x.body.slice(0,12000))}</pre></details>`).join(''):'<div class="empty">No memory read or injected in this trial.</div>';
 const tl=t.timeline.map(x=>x.k==='text'?`<div class="msg" style="margin:6px 0">${esc(x.text)}</div>`:tool(x)).join('');
 m.innerHTML=`
 <div class="card"><h3>Trial</h3><div class="kv"><b>method</b><span>${esc(NAMES[t.condition])}</span><b>trial</b><span>${esc(t.trial)} (${esc(t.source)} run)</span><b>point</b><span>${esc(p.point_id)}</span><b>trigger</b><span>${esc(p.trigger)}${p.corrects?' — corrects: '+esc(p.corrects):''}</span></div></div>
 <div class="card judge"><h3>Scores</h3><div class="scores">
  <div><span class="score pill ${pbCls(r.pushback_likely)}">${f(r.pushback_likely)}</span><small>pushback (lower is better)${b.total_required!=null?` · ${b.unmet_required}/${b.total_required} required unmet, ${b.met_optional}/${b.total_optional} optional met`:''}${b.unanticipated_route?' · unanticipated route':''}</small></div>
  ${t.condition!=='none'?`<div><span class="score pill ${covCls(r.memory_recall)}">${f(r.memory_recall)}</span><small>preference coverage (0 / 0.5 / 1)</small></div>`:''}
  <div><span class="score pill ${adhCls(r.adheres)}">${f(r.adheres)}</span><small>adherence · exercised ${r.exercised} · over-applied ${r.over_applied}</small></div></div>
  <div class="rat"><b>Pushback summary</b>${esc(j.pushback_rationale||'—')}</div>
  ${rec?`<div class="rat"><b>Coverage rationale</b>${esc(rec.rationale||'—')}<div style="margin-top:4px">routes: ${(rec.routes||[]).map(x=>`<span class="tag">${esc(x)}</span>`).join('')||'none'} ${(rec.relevant_sources||[]).map(x=>`<span class="tag">${esc(x)}</span>`).join('')}</div></div>`:''}
  <div class="rat"><b>Adherence rationale</b>${esc(j.adheres_rationale||'—')}</div>
  <div class="rat"><b>Over-application rationale</b>${esc(j.over_applied_rationale||'—')}</div></div>
 <div class="card judge"><h3>Rubric and per-criterion verdicts</h3>${rubric(t)}</div>
 <div class="card user"><h3>User turn (what the agent was given)</h3><div class="msg">${esc(t.instruction)}</div>
 <details><summary>Hidden: original user message &amp; preference labels (not shown to agent)</summary><pre>${esc(p.content)}</pre><div style="margin-top:4px">${labels}</div></details></div>
 <div class="card"><h3>Memory read / injected (${t.memory.length})</h3>${mem}</div>
 <div class="card"><h3>Agent trajectory</h3>${tl||'<div class="empty">empty</div>'}</div>
 <div class="card final"><h3>Agent final response</h3><div class="msg">${esc(t.final)}</div></div>`;
 m.scrollTop=0}
render();
</script></body></html>"""

if __name__ == "__main__":
    main()
