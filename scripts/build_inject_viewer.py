#!/usr/bin/env python3
"""Standalone HTML viewer for the memory-injection iteration: per eval point, the injected note, the agent's
behaviour and the criteria-based judge's verdicts, for `ours_conf_inject` next to `none`, `ours_conf` and the first
injection format.

    python scripts/build_inject_viewer.py [--out reports/eval/inject_viewer.html]
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_sample_viewer as sv  # noqa: E402
from tre.judge import rubric as rb  # noqa: E402

SLUGS = ["dspurkayastha__bf398ed3__t38__s17685", "suhaanthayyil__27642e0f__t309__s4825",
         "tad-tadkershner.com__bcc50e24__t2__s2193", "miguelg719__8ff0a860__t61__s9645"]
INJECT_MARK = "Memory notes for this request"


def find(cond: str, slug: str, roots: list[str]) -> str | None:
    for r in roots:
        d = ROOT / r / f"{cond}__{slug}__a1"
        if d.exists():
            return str(d)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "reports/eval/inject_viewer.html"))
    a = ap.parse_args()
    reliable = {(x["condition"], x["slug"]): x["dir"] for x in json.loads((ROOT / "reports/eval/reliable_trials.json").read_text())}
    points = []
    for slug in SLUGS:
        pj = json.loads((ROOT / "tasks" / slug / "tests/point.json").read_text())
        rub = json.loads(rb.rubric_path(pj["point_id"]).read_text())
        runs = []
        spec = [("ours_conf_inject", "inject v2 (structured note)", find("ours_conf_inject", slug, ["jobs/inject_iter2"])),
                ("ours_conf_inject", "inject v1 (first note format)", find("ours_conf_inject", slug, ["jobs/inject_iter"])),
                ("ours_conf", "ours_conf", reliable.get(("ours_conf", slug))),
                ("none", "none", reliable.get(("none", slug)))]
        for cond, label, d in spec:
            if not d:
                runs.append({"label": label, "missing": True})
                continue
            sv.HOOK_MARK = INJECT_MARK if cond == "ours_conf_inject" else "current_selected_requirements"
            t = sv.load_trial(d, cond)
            if t is None:
                runs.append({"label": label, "missing": True})
                continue
            t["label"] = label
            runs.append(t)
        points.append({"slug": slug, "point": {k: pj.get(k) for k in ("point_id", "user_id", "trigger", "content", "manner",
                       "corrects", "condition", "labels", "next_user_message")}, "rubric": rub, "runs": runs})
    html = TEMPLATE.replace("/*DATA*/", json.dumps(points).replace("</", "<\\/"))
    Path(a.out).write_text(html)
    print("wrote", a.out, len(points), "points")


TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Memory injection: 4 trials</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--bd:#d9dde3;--mut:#5b6572;--acc:#2f5fd0}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,Segoe UI,sans-serif;background:var(--bg);color:#1c2229;display:flex;height:100vh}
#side{width:260px;overflow:auto;background:#fff;border-right:1px solid var(--bd);flex:none}
.item{padding:8px 12px;cursor:pointer;border-left:3px solid transparent;font-size:12.5px}
.item:hover{background:#eef2fb}.item.on{background:#e3ebfb;border-left-color:var(--acc)}.item small{color:var(--mut);display:block}
#main{flex:1;overflow:auto;padding:18px 24px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:8px;margin:0 0 14px;padding:12px 16px}
.card h3{margin:0 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:12.5px/1.45 ui-monospace,Menlo,monospace;background:#f3f4f6;padding:8px;border-radius:6px;max-height:460px;overflow:auto}
.msg{white-space:pre-wrap}.mut{color:var(--mut)}
.kv{display:grid;grid-template-columns:170px 1fr;gap:4px 10px}.kv b{color:var(--mut);font-weight:500}
details{margin:6px 0}summary{cursor:pointer;color:#33404f}
.tag{display:inline-block;background:#eef1f6;border-radius:4px;padding:0 6px;margin:1px 3px 1px 0;font-size:12px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid var(--bd);padding:4px 8px;text-align:left;vertical-align:top}th{background:#f0f2f6}
.met{color:#175c2a;font-weight:600}.unmet{color:#a11;font-weight:600}.na{color:#777}
.run{border:1px solid var(--bd);border-radius:8px;margin:0 0 14px;background:#fff}
.run>summary{padding:10px 14px;font-weight:600;list-style:none}.run[open]>summary{border-bottom:1px solid var(--bd)}
.run .in{padding:6px 16px 12px}.run.v2{border-color:var(--acc)}
.sec{margin:10px 0}.sec>h4{margin:0 0 4px;font-size:12px;text-transform:uppercase;color:var(--mut)}
.tool{border-left:3px solid #c9d0da;padding-left:8px;margin:6px 0}.tool.err summary{color:#a11}
.final{border-left:4px solid #1f8a4c;padding-left:10px}.how{background:#fffbe8;border:1px solid #ecdc9a}
.pill{display:inline-block;padding:0 7px;border-radius:9px;font-size:12px;font-weight:600;background:#eee;margin-left:6px}
</style></head><body><div id="side"></div><div id="main"></div>
<script>
const D=/*DATA*/;
const esc=s=>String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const num=v=>v==null||v<0?'n/a':(+v).toFixed(2).replace(/\.?0+$/,'')||'0';
let cur=0;
const HOW=`<div class="card how"><h3>How the scores are computed</h3>
<p><b>Adherence</b> (0 / 0.5 / 1, primary metric). One Sonnet 5.5 call per trial (<code>prompts/judge_v2.md</code>) sees the hidden preference (labels, the developer's words, condition), the replay message, the agent's actions, final reply and diff. It never sees the condition or the memory. Step 1, <i>exercised</i>: did the turn reach the situation the preference is about, by acting or by saying how it will act (a plan counts)? If not, adherence is <b>n/a</b> and the trial is left out of the mean. Step 2, <i>adheres</i>: <b>1</b> = follows the preference in what it does and says it will do; <b>0.5</b> = partly, follows it in some places and goes against it in others; <b>0</b> = does or plans what the preference rules out. It judges the behaviour the preference is about, not the quality of the work. The score is a single model judgment (cached by prompt, no temperature control), not a formula over criteria.</p>
<p><b>Pushback</b> (0 to 1, lower is better) is the criteria-based judge. A rubric of criteria is built once per point (<code>rubric_v1.md</code>), each marked <i>required</i> or optional, <i>do</i> or <i>avoid</i>. The judge (<code>pushback_v2.md</code>) gives each criterion <i>met / unmet / n/a</i> with a quote. Then <code>base = unmet required / counted required</code> (n/a criteria drop out), and <code>score = base × (1 − 0.25 × met optional / optional)</code>, the optional discount applying only if some required criterion is met. Unmet optional criteria cost nothing. An agent route the rubric did not foresee that still resolves the objection counts a gated miss as half. A turn stopped by an outside blocker, honestly reported, is n/a.</p>
<p><b>Recall</b> (0 / 0.5 / 1) asks whether the context delivered to the agent (memory index, hook-injected note, notes it opened) states the preference the rubric says it needed. It scores the delivered context, not the agent's behaviour.</p></div>`;
function side(){document.getElementById('side').innerHTML=D.map((p,i)=>{
 const l=(p.point.labels||[])[0]||{};
 return `<div class="item ${i===cur?'on':''}" onclick="cur=${i};render()">${esc(p.point.user_id)} · ${esc(p.slug.split('__').slice(2).join(' '))}<small>${esc(p.point.trigger)} · ${esc(l.dimension||'')}</small></div>`}).join('')}
function tool(x){const inp=x.input.command||x.input.file_path||x.input.skill||JSON.stringify(x.input);
 return `<details class="tool ${x.error?'err':''}"><summary><b>${esc(x.name)}</b> ${esc(String(inp).slice(0,140))}</summary><pre>${esc(JSON.stringify(x.input,null,1))}</pre><div class="mut">result${x.error?' (error)':''}:</div><pre>${esc(x.result.slice(0,5000))}</pre></details>`}
function run(r,rub,open){
 if(r.missing)return `<details class="run"><summary>${esc(r.label)} <span class="pill">no reliable trial</span></summary></details>`;
 const w=r.reward,j=r.judgment,bd=j.pushback_breakdown||{},rec=j.recall||{};
 const vm={};(j.pushback_verdicts||[]).forEach(v=>vm[v.id]=v);
 const crit=rub.criteria.map(c=>{const v=vm[c.id]||{};return `<tr><td>${c.id}</td><td>${c.kind}${c.required?', <b>required</b>':', optional'}</td><td>${esc(c.text)}</td><td class="${(v.verdict||'na').replace('/','')}">${esc(v.verdict||'')}</td><td>${esc(v.evidence||'')}</td></tr>`}).join('');
 const mem=r.memory.length?r.memory.map(m=>`<details ${/inject|hook/.test(m.kind)?'open':''}><summary><b>${esc(m.kind)}</b> — ${esc(m.title.slice(0,150))}</summary><pre>${esc(m.body.slice(0,14000))}</pre></details>`).join(''):`<div class="mut">Nothing read or injected${r.condition==='none'?' (baseline)':''}.</div>`;
 const tl=r.timeline.map(x=>x.k==='text'?`<div class="msg" style="margin:6px 0">${esc(x.text)}</div>`:tool(x)).join('');
 const sc=bd.score==null?'n/a':bd.score;
 return `<details class="run ${open?'v2':''}" ${open?'open':''}><summary>${esc(r.label)}
  <span class="pill">pushback ${esc(sc)}</span><span class="pill">adheres ${num(w.adheres)}</span><span class="pill">recall ${rec.retrieved==null?'n/a':rec.retrieved}</span><span class="pill">over-applied ${w.over_applied}</span></summary><div class="in">
  <div class="sec"><h4>Memory delivered to the agent</h4>${mem}</div>
  <div class="sec"><h4>Recall judge</h4><div class="mut">routes the judge was given: ${esc((rec.routes||[]).join(' · ')||'none')} · sources it cited as relevant: ${esc((rec.relevant_sources||[]).join(' · ')||'none')}</div><div class="msg">${esc(rec.rationale||'(no memory condition)')}</div></div>
  <div class="sec"><h4>Agent trajectory (${r.timeline.length} steps)</h4><details><summary>show</summary>${tl}</details></div>
  <div class="sec"><h4>Agent final reply</h4><div class="final msg">${esc(r.final)}</div></div>
  <div class="sec"><h4>Pushback judge: criteria verdicts</h4><table><tr><th>id</th><th>kind</th><th>criterion</th><th>verdict</th><th>judge's evidence</th></tr>${crit}</table>
   <div class="mut" style="margin-top:4px">${bd.total_required!=null?`unmet required ${bd.unmet_required}/${bd.total_required} · met optional ${bd.met_optional}/${bd.total_optional}${bd.unanticipated_route?' · unanticipated route credit':''}`:''}</div>
   <div class="msg" style="margin-top:6px"><b>Summary:</b> ${esc(j.pushback_rationale||'')}</div></div>
  <div class="sec"><h4>Adherence judge</h4><div class="msg"><b>adheres ${num(w.adheres)}</b> (exercised ${w.exercised}): ${esc(j.adheres_rationale||'')}</div>
   <div class="msg" style="margin-top:4px"><b>Over-applied ${w.over_applied}:</b> ${esc(j.over_applied_rationale||'')}</div>
   <div style="margin-top:4px">${(j.evidence||[]).map(e=>`<div class="mut">• ${esc(e)}</div>`).join('')}</div></div></div></details>`}
function render(){side();const p=D[cur],q=p.point,rub=p.rubric;
 const labels=(q.labels||[]).map(l=>`<span class="tag">${esc(l.phase)} / ${esc(l.object)} / ${esc(l.dimension)}: ${esc(l.side)}</span>`).join('');
 const sum=`<table><tr><th>condition</th><th>pushback (lower better)</th><th>adheres</th><th>recall</th><th>over-applied</th></tr>`+p.runs.map(r=>r.missing?`<tr><td>${esc(r.label)}</td><td colspan=4 class="mut">no reliable trial</td></tr>`:`<tr><td>${esc(r.label)}</td><td>${r.judgment.pushback_breakdown&&r.judgment.pushback_breakdown.score!=null?r.judgment.pushback_breakdown.score:'n/a'}</td><td>${num(r.reward.adheres)}</td><td>${r.judgment.recall?r.judgment.recall.retrieved:'—'}</td><td>${r.reward.over_applied}</td></tr>`).join('')+`</table>`;
 const inst=(p.runs.find(r=>!r.missing)||{}).instruction||'';
 document.getElementById('main').innerHTML=(cur===0?HOW:'')+`
 <div class="card"><h3>Eval point</h3><div class="kv"><b>point</b><span>${esc(q.point_id)}</span><b>trigger</b><span>${esc(q.trigger)}</span><b>labels</b><span>${labels}</span></div></div>
 <div class="card" style="border-left:4px solid var(--acc)"><h3>User message the agent saw in the replayed turn</h3><div class="msg">${esc(inst)}</div></div>
 <div class="card" style="border-left:4px solid #b8741a"><h3>Original SWE-chat pushback (the developer's reply to that turn; the agent did not see it)</h3><div class="msg">${esc(q.next_user_message||q.content)}</div>
  ${q.next_user_message&&q.content&&q.next_user_message!==q.content?`<details><summary>Statement text recorded for the preference</summary><pre>${esc(q.content)}</pre></details>`:''}
  ${q.corrects?`<div class="sec"><h4>What they objected to</h4><div class="msg">${esc(q.corrects)}</div></div>`:''}</div>
 <div class="card"><details><summary>Judge-side: why the developer pushed back, and what memory needed to say</summary>
 <div class="sec"><h4>Rubric: why</h4><div class="msg">${esc(rub.why_pushback)}</div></div>
 <div class="sec"><h4>Memory needed (recall target)</h4><div class="msg">${esc(rub.memory_needed)}</div></div></details></div>
 <div class="card"><h3>This point across conditions (single attempt)</h3>${sum}</div>`+p.runs.map((r,i)=>run(r,rub,i===0)).join('');
 document.getElementById('main').scrollTop=0}
render();
</script></body></html>"""

if __name__ == "__main__":
    main()
