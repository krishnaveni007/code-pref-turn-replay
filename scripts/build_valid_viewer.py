#!/usr/bin/env python3
"""Viewer for turns that have a valid (reliable) replay in every baseline condition, with `ours_conf_inject` (inject v2)
run on the same turns. Conditions: none, ours, ours_conf, tellonce_select, pskills_skill, ours_conf_inject.

    python scripts/build_valid_viewer.py --slugs slugs.txt --inject-root jobs/inject_valid [--out reports/eval/valid_viewer.html]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_inject_viewer as biv  # noqa: E402
import build_sample_viewer as sv  # noqa: E402
from tre.judge import rubric as rb  # noqa: E402

BASE = [("none", "none"), ("ours", "ours"), ("ours_conf", "ours_conf"), ("tellonce_select", "tellonce_select"),
        ("pskills_skill", "pskills_skill")]
WRAPPED = [("tellonce → MEMORY.md", "tellonce_mem"), ("pskills → MEMORY.md", "pskills_mem")]
INJECT = "ours_conf_inject (inject v2)"
INDEXED = ("ours", "ours_conf", "tellonce_mem", "pskills_mem", "ours_conf_inline")  # conditions whose memory folder is auto-loaded


def add_index(t: dict, trial_dir: str, cond: str) -> None:
    """The auto-loaded MEMORY.md is not a tool call, so the session parser misses it: add it from the condition dir."""
    if cond not in INDEXED:
        return
    cfg = next(iter(sorted(Path(trial_dir).glob("*/config.json"))), None)
    if cfg is None:
        return
    cd = json.loads(cfg.read_text())["agent"]["kwargs"].get("condition_dir")
    f = Path(cd) / "memory" / "MEMORY.md" if cd else None
    if f and f.exists():
        t["memory"].insert(0, {"kind": "auto-loaded MEMORY.md", "title": "MEMORY.md (in context from the start)",
                               "body": f.read_text()})


def memfiles(trial_dir: str) -> dict:
    """Everything the condition put in front of the agent: its memory/ folder, plus any hook/skill/context files."""
    cfg = next(iter(sorted(Path(trial_dir).glob("*/config.json"))), None)
    if cfg is None:
        return {}
    cd = json.loads(cfg.read_text())["agent"]["kwargs"].get("condition_dir")
    out = {}
    if cd and Path(cd).is_dir():
        for f in sorted(Path(cd).rglob("*")):
            if f.is_file() and f.suffix in (".md", ".json", ".txt", ".py", ".yaml", ".yml") and f.name not in ("inspect.md", "meta.json", "cells.json"):
                try:
                    out[str(f.relative_to(cd))] = f.read_text()
                except (OSError, UnicodeDecodeError):
                    pass
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slugs", required=True, help="file with one task slug per line")
    ap.add_argument("--inject-root", default="jobs/inject_valid")
    ap.add_argument("--memwrap-root", default="jobs/memwrap")
    ap.add_argument("--inline-root", default="jobs/inline")
    ap.add_argument("--exclude", nargs="*", default=[], help="slugs shown but left out of the means")
    ap.add_argument("--out", default=str(ROOT / "reports/eval/valid_viewer.html"))
    a = ap.parse_args()
    reliable = {(x["condition"], x["slug"]): x["dir"]
                for x in json.loads((ROOT / "reports/eval/reliable_trials.json").read_text())}
    points = []
    for slug in Path(a.slugs).read_text().split():
        pj = json.loads((ROOT / "tasks" / slug / "tests/point.json").read_text())
        rub = json.loads(rb.rubric_path(pj["point_id"]).read_text())
        spec = [(INJECT, "ours_conf_inject", biv.find("ours_conf_inject", slug, [a.inject_root]))]
        spec += [(lab, c, reliable.get((c, slug))) for lab, c in BASE]
        spec += [(lab, c, biv.find(c, slug, [a.memwrap_root])) for lab, c in WRAPPED]
        spec += [("ours_conf inline (1 file)", "ours_conf_inline", biv.find("ours_conf_inline", slug, [a.inline_root]))]
        runs = []
        for label, cond, d in spec:
            t = None
            if d:
                sv.HOOK_MARK = biv.INJECT_MARK if cond == "ours_conf_inject" else "current_selected_requirements"
                t = sv.load_trial(d, cond)
                if t is not None:
                    add_index(t, d, cond)
                    t["memfiles"] = memfiles(d)
            if t is None:
                runs.append({"label": label, "missing": True})
            else:
                t["label"] = label
                runs.append(t)
        meta = {}
        inj = [r for r in runs if r["label"] == INJECT and not r.get("missing")]
        if inj:
            cm = sorted((ROOT / a.inject_root / f"ours_conf_inject__{slug}__a1").glob("*/config.json"))
            try:
                cd = json.loads(cm[0].read_text())["agent"]["kwargs"]["condition_dir"]
                m = json.loads((Path(cd) / "meta.json").read_text())
                meta = {"selection": m.get("selection"), "injected_notes": m.get("injected_notes")}
            except (IndexError, KeyError, OSError, json.JSONDecodeError):
                pass
        points.append({"slug": slug, "excluded": slug in a.exclude, "inject_meta": meta, "rubric": rub, "runs": runs,
                       "point": {k: pj.get(k) for k in ("point_id", "user_id", "trigger", "content", "manner",
                                                        "corrects", "condition", "labels", "next_user_message")}})
    t = biv.TEMPLATE
    t = t.replace("<title>Memory injection: 4 trials</title>", "<title>Valid turns: 9 conditions</title>")
    t = t.replace("let cur=0;", "let cur=-1;")
    t = t.replace("document.getElementById('side').innerHTML=D.map(",
                  "document.getElementById('side').innerHTML=`<div class=\"item ${cur===-1?'on':''}\" onclick=\"cur=-1;render()\">"
                  "<b>Overview</b><small>all points × conditions</small></div><div class=\"item ${cur===-2?'on':''}\" onclick=\"cur=-2;render()\">"
                  "<b>Memory files</b><small>compare methods per turn</small></div>`+D.map(")
    t = t.replace("function render(){side();const p=D[cur]", "function render(){side();if(cur===-1)return overview();if(cur===-2)return memview();const p=D[cur]")
    t = t.replace("(cur===0?HOW:'')+`", "`")
    t = t.replace("function side(){", OVERVIEW_JS + "\nfunction side(){", 1)
    t = t.replace("<td>${esc(r.label)}</td><td colspan=4", "<td>${esc(r.label)}</td><td colspan=4")
    Path(a.out).write_text(t.replace("/*DATA*/", json.dumps(points).replace("</", "<\\/")))
    print("wrote", a.out, len(points), "points")


OVERVIEW_JS = r"""
const ORDER=['ours_conf_inject (inject v2)','none','ours','ours_conf','tellonce_select','tellonce → MEMORY.md','pskills_skill','pskills → MEMORY.md','ours_conf inline (1 file)'];
function cellOf(r){if(!r||r.missing)return null;const bd=(r.judgment||{}).pushback_breakdown||{};const rec=(r.judgment||{}).recall;
 return {pb:bd.score==null?null:bd.score,adh:(r.reward.adheres==null||r.reward.adheres<0)?null:r.reward.adheres,rec:rec?rec.retrieved:null,blocked:!!bd.blocked}}
const mean=a=>a.length?(a.reduce((x,y)=>x+y,0)/a.length):null;
const f2=v=>v==null?'–':(+v).toFixed(2);
let memTurn=0;
function memview(){
 const p=D[memTurn];
 const opts=D.map((q,i)=>`<option value="${i}" ${i===memTurn?'selected':''}>${esc(q.point.user_id)} ${esc(q.slug.split('__').slice(2).join(' '))}</option>`).join('');
 const cols=ORDER.map(l=>{const r=p.runs.find(x=>x.label===l);
  if(!r||r.missing)return `<div class="mcol"><h4>${esc(l)}</h4><p class="mut">no run</p></div>`;
  const mf=r.memfiles||{};const names=Object.keys(mf);
  const tot=names.reduce((a,n)=>a+mf[n].length,0);
  const body=names.length?names.map(n=>`<details ${n.endsWith('MEMORY.md')?'open':''}><summary>${esc(n)} <small>(${mf[n].length} chars)</small></summary><pre>${esc(mf[n])}</pre></details>`).join(''):'<p class="mut">no memory files (baseline without memory)</p>';
  return `<div class="mcol"><h4>${esc(l)}</h4><small class="mut">${names.length} file(s), ${tot} chars</small>${body}</div>`}).join('');
 document.getElementById('main').innerHTML=`<div class="card"><h3>Memory files per method</h3>
 <p>Turn: <select onchange="memTurn=+this.value;memview()">${opts}</select></p>
 <p class="mut">Trigger: ${esc(p.point.trigger)}. Files are what the condition installed for this turn (memory/ folder, hooks, skills, injected context). MEMORY.md is expanded by default.</p>
 <style>.mgrid{display:flex;gap:10px;overflow-x:auto;align-items:flex-start}.mcol{min-width:340px;max-width:340px;border:1px solid #ddd;border-radius:6px;padding:8px}.mcol pre{white-space:pre-wrap;font-size:11px;max-height:420px;overflow:auto;background:#f6f6f6;padding:6px}</style>
 <div class="mgrid">${cols}</div></div>`;
 document.getElementById('main').scrollTop=0}
function overview(){
 const rows=D.map(p=>({p,c:Object.fromEntries(ORDER.map(l=>[l,cellOf(p.runs.find(r=>r.label===l))]))}));
 const head='<tr><th>point</th><th>trigger</th><th>injected (gold cell)</th>'+ORDER.map(l=>`<th>${esc(l.replace(' (inject v2)',''))}${l.includes('inject')?' ★':''}<br><small>pushback / adheres / recall</small></th>`).join('')+'</tr>';
 const body=rows.map(({p,c},i)=>{const sel=(p.inject_meta.selection||[]).map(s=>s.status+(s.tier?' '+s.tier:'')).join(', ')||'?';
  return `<tr ${p.excluded?'style="opacity:.45"':''}><td><a href="#" onclick="cur=${i};render();return false">${esc(p.point.user_id)} ${esc(p.slug.split('__').slice(2).join(' '))}</a>${p.excluded?' <small>(excluded from means)</small>':''}</td><td>${esc(p.point.trigger)}</td><td>${esc(sel)}</td>`+ORDER.map(l=>{const x=c[l];
   return x?`<td>${f2(x.pb)}${x.blocked?' (blocked)':''} / ${f2(x.adh)} / ${x.rec==null?'–':x.rec}</td>`:'<td class="mut">no run</td>'}).join('')+'</tr>'}).join('');
 const m=(k)=>ORDER.map(l=>{const v=rows.filter(r=>!r.p.excluded).map(r=>r.c[l]).filter(x=>x&&x[k]!=null).map(x=>x[k]);return {m:mean(v),n:v.length}});
 const mp=m('pb'),ma=m('adh'),mr=m('rec');
 const ok=rows.filter(r=>!r.p.excluded&&ORDER.every(l=>r.c[l]&&r.c[l].pb!=null&&r.c[l].adh!=null));
 const mm=(k)=>ORDER.map(l=>({m:mean(ok.map(r=>r.c[l][k]).filter(x=>x!=null)),n:ok.length}));
 const foot=(lab,arr)=>`<tr><th colspan=3>${lab}</th>`+arr.map(x=>`<th>${f2(x.m)} <small>(n=${x.n})</small></th>`).join('')+'</tr>';
 document.getElementById('main').innerHTML=HOW+`<div class="card"><h3>Overview: ${D.length} turns valid in every baseline, one attempt each</h3>
 <p class="mut">★ = ours_conf_inject with the structured note, injected by hook for the point's gold phase/dimension (oracle). Cells: pushback (lower is better; blank = n/a or blocked) / adherence / recall (blank for none). Means use only the cells that have a value and leave out greyed rows; n differs by column, so read them as indicative.</p>
 <table>${head}${body}${foot('mean pushback (lower better)',mp)}${foot('mean adherence',ma)}${foot('mean recall',mr)}${foot('MATCHED turns only: pushback',mm('pb'))}${foot('MATCHED turns only: adherence',mm('adh'))}${foot('MATCHED turns only: recall',mm('rec'))}</table><p class="mut">Matched = the ${ok.length} non-excluded turns that have both a pushback score and an adherence score in every column.</p></div>`;
 document.getElementById('main').scrollTop=0}
"""

if __name__ == "__main__":
    main()
