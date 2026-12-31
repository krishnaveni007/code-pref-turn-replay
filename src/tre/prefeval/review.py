"""One local page to check the frozen rubrics by hand. It holds participant text: keep it under inspect/, share it privately.

Codebook labels, earlier statements, scores and Opus's own `fit` rating are left out, so they cannot sway the reviewer.
"""

from __future__ import annotations

import json
from pathlib import Path

from tre.judge import rubric as rb
from tre.prefeval import build as bd
from tre.prefeval import share

CSS = """
:root{color-scheme:light dark;--bg:#fbfbfa;--fg:#1f2328;--mut:#5c646d;--line:#d9dcdf;--card:#fff;--acc:#0b5cad;--corr:#fbe0cf;--unp:#d9e6f7;--new:#f6e7b0}
@media(prefers-color-scheme:dark){:root{--bg:#17191c;--fg:#e7e9eb;--mut:#a7afb7;--line:#3a4046;--card:#1f2226;--acc:#7db7f5;--corr:#5a3620;--unp:#23405f;--new:#574a17}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);z-index:1}
.bar{max-width:900px;margin:0 auto;padding:10px 20px;display:flex;gap:10px 14px;align-items:center;flex-wrap:wrap}
h1{font-size:17px;margin:0}main{max-width:900px;margin:0 auto;padding:20px}
.intro{margin:0 0 20px}.intro p{margin:0 0 8px}
article{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:18px;margin-bottom:22px;scroll-margin-top:110px}
h2{font-size:15px;margin:0 0 12px;overflow-wrap:anywhere}h3{font-size:13px;color:var(--mut);margin:16px 0 4px;font-weight:600}
.box{white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--line);border-radius:6px;padding:8px 12px;max-height:240px;overflow:auto}
.tag{border-radius:4px;padding:2px 8px;font-size:13px;font-weight:500;margin-left:6px;white-space:nowrap}
.correction{background:var(--corr)}.unprompted{background:var(--unp)}.new{background:var(--new)}
.pref{border-top:1px solid var(--line);margin-top:18px;padding-top:14px}.mem{font-weight:600}.mut{color:var(--mut);font-size:14px}
.crit{margin:14px 0 0 18px}
fieldset{border:0;padding:0;margin:8px 0 0;min-width:0}legend{padding:0;float:left;margin-right:14px}
label{display:inline-block;margin-right:14px;cursor:pointer;padding:2px 0}
textarea{width:100%;min-height:44px;margin-top:14px}
textarea,input[type=text],select,button{font:inherit;background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:5px 9px}
input[type=text]{width:130px}button{border-color:var(--acc);color:var(--acc);cursor:pointer}
summary{cursor:pointer;color:var(--acc);margin-top:12px}:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
"""
JS = """
const D=JSON.parse(document.getElementById('d').textContent),K='pref-review:'+D.rubric_set;let A={};
try{A=JSON.parse(localStorage.getItem(K)||'{}')}catch(e){}
const $=i=>document.getElementById(i),el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const keys=new Map();
function done(i){return keys.get(i).every(k=>A[k])}
function save(){let ok=true;try{localStorage.setItem(K,JSON.stringify(A))}catch(e){ok=false}
const n=D.rows.filter(r=>done(r.point_id)).length;$('n').textContent=n+' of '+D.rows.length+' turns done'+(ok?'':' (answers are not being saved in this browser, export before closing)')}
function ask(id,q,k,opts){keys.get(id).push(k);const f=el('fieldset');f.append(el('legend','mut',q));
for(const o of opts){const l=el('label'),i=el('input');i.type='radio';i.name=k;i.value=o;i.checked=A[k]===o;i.onchange=()=>{A[k]=o;save()};l.append(i,' '+o);f.append(l)}return f}
const m=$('list');
D.rows.forEach((r,i)=>{const id=r.point_id,a=el('article');keys.set(id,[]);a.dataset.id=id;a.dataset.g=r.label_assisted?'new':r.trigger;
const h=el('h2','',(i+1)+'. '+id.replace('swechat::','')+' ');h.append(el('span','tag '+r.trigger,r.trigger==='correction'?'Correction':'Unprompted'));
if(r.label_assisted)h.append(el('span','tag new','New'));a.append(h);
if(r.before){const d=el('details');d.append(el('summary','','What the agent had said before'),el('div','box',r.before));a.append(d)}
a.append(el('h3','','What the graded agent is asked'),el('div','box',r.replay_message));
if(r.reply){const d=el('details');d.append(el('summary','','What the original agent replied'),el('div','box',r.reply));a.append(d)}
a.append(el('h3','',r.trigger==='correction'?'What the developer said next':'What was removed from the message'),el('div','box',r.source));
r.preferences.forEach(p=>{const s=el('section','pref');s.append(el('div','mem',p.memory_needed));
if(p.testable==='no'){s.append(el('div','mut','Not scored. '+p.testable_why),ask(id,'Is it right to leave this out?',id+'|'+p.id,['yes','no, score it']));a.append(s);return}
s.append(el('div','mut',(p.testable==='yes'?'Every agent turn can be checked on this. ':'Checked only if the turn gets that far. ')+p.testable_why));
s.append(ask(id,'Is this the right preference?',id+'|'+p.id,['right','too broad','too narrow','not a preference']));
r.criteria.filter(c=>c.preference_id===p.id).forEach(c=>{const d=el('div','crit');
d.append(el('div','',(c.kind==='do'?'Must do: ':'Must not do: ')+c.text));
if(c.applies_when!=='always')d.append(el('div','mut','Checked only when: '+c.applies_when));
d.append(el('div','mut','Would fail: '+c.unmet_example),el('div','mut','Would pass: '+c.met_example),
ask(id,'Is this check fair, and only about the preference?',id+'|'+c.id,['good','needs edit','drop']));s.append(d)});a.append(s)});
const t=el('textarea'),nk=id+'|note';t.placeholder='Notes, wording to change, or a missed preference';t.setAttribute('aria-label','Notes for turn '+(i+1));t.value=A[nk]||'';t.oninput=()=>{A[nk]=t.value;save()};a.append(t);m.append(a)});
function show(){const g=$('g').value;m.querySelectorAll('article').forEach(a=>{const i=a.dataset.id;
a.hidden=!(g==='all'||g===a.dataset.g||(g==='open'&&!done(i))||(g==='flag'&&keys.get(i).some(k=>A[k]&&!['right','good','yes'].includes(A[k]))))});
$('empty').hidden=[...m.children].some(a=>!a.hidden)}
$('g').onchange=show;
$('next').onclick=()=>{let a=[...m.children].find(x=>!x.hidden&&!done(x.dataset.id));if(!a){$('g').value='all';show();a=[...m.children].find(x=>!done(x.dataset.id))}
if(a){a.scrollIntoView();const u=keys.get(a.dataset.id).find(k=>!A[k]);a.querySelector('input[name="'+CSS.escape(u)+'"]').focus({preventScroll:true})}};
$('who').value=A._reviewer||'';$('who').oninput=()=>{A._reviewer=$('who').value.trim();save()};
$('x').onclick=()=>{const w=A._reviewer;if(!w){$('msg').textContent='Enter your name first.';$('who').focus();return}
const {_reviewer,...answers}=A,b=el('a');b.href=URL.createObjectURL(new Blob([JSON.stringify({rubric_set:D.rubric_set,reviewer:w,turns_done:D.rows.filter(r=>done(r.point_id)).length,answers},null,1)],{type:'application/json'}));
b.download='pref_v2_review_'+w.toLowerCase().replace(/[^a-z0-9]+/g,'_')+'.json';b.click();$('msg').textContent='Exported '+b.download};
save();
"""
HTML = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Preference rubric review</title><style>%(css)s</style></head><body>
<header><div class="bar"><h1>Preference rubric review</h1><span class="mut" id="n"></span>
<label>Show <select id="g"><option value="all">all turns</option><option value="new">the %(new)d new turns</option>
<option value="correction">other corrections</option><option value="unprompted">other unprompted</option>
<option value="open">not finished</option><option value="flag">with a problem marked</option></select></label>
<button id="next">Next unfinished</button><label>Name <input type="text" id="who" autocomplete="off"></label>
<button id="x">Export answers</button><span class="mut" id="msg" role="status"></span></div></header>
<main><div class="intro"><p>Each turn lists the preferences we think the developer showed, in bold, and the checks the judge applies.
Mark whether each preference is right and whether each check is fair.</p>
<p>A check is fair if an agent that knew only the preference and the message could pass it. Please review without comparing answers first.</p>
<p class="mut">The first %(new)d turns are new. Answers save in this browser. Rubric set %(set)s. This page quotes participants, so share it privately.</p></div>
<div id="list"></div><p id="empty" class="mut" hidden>No turns match this filter.</p></main>
<script type="application/json" id="d">%(data)s</script><script>%(js)s</script></body></html>"""


def page(rows: list[dict], rubric_set: str) -> str:
    data = json.dumps({"rubric_set": rubric_set, "rows": rows}, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\u0021--")
    return HTML % {"css": CSS, "js": JS, "new": sum(r["label_assisted"] for r in rows), "set": rubric_set, "data": data}


def write(out: Path) -> dict:
    rset, rows = share.require(), []
    for i in share.manifest()["rubrics"]:
        r, o = bd.load(i), rb.original_turn(i)
        before = rb._ctx(o["context"])
        prefs = [{k: x[k] for k in ("id", "memory_needed", "testable", "testable_why")} for x in r["preferences"]]
        rows.append({k: r[k] for k in ("point_id", "trigger", "replay_message", "source", "criteria")} | {"preferences": prefs} |
                    {"label_assisted": bool(r.get("label_assisted")), "reply": o["ev"]["final_reply"] or "",
                     "before": before.replace("The agent's last message before it:\n", "").replace("<previous_agent_message>", "")
                     .replace("</previous_agent_message>", "").strip()})
    rows.sort(key=lambda r: (not r["label_assisted"], r["trigger"], r["point_id"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(rows, rset))
    return {"page": str(out), "turns": len(rows), "new": sum(r["label_assisted"] for r in rows), "rubric_set": rset,
            "answers_per_reviewer": sum(len(r["preferences"]) + len(r["criteria"]) for r in rows)}
