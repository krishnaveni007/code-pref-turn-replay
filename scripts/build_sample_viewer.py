#!/usr/bin/env python3
"""Sample N trials per baseline from jobs/eval and write a standalone HTML viewer.

Per trial it shows: the user turn (as the agent saw it + the hidden original message / preference labels),
the memory the agent received or read, the agent's response (text + tool calls), and the judge's
adheres / pushback rationale.

    python scripts/build_sample_viewer.py [--n 5] [--seed 0] [--out reports/eval/sample_viewer.html]
        [--include-na]   # also sample trials whose pushback is n/a (default: only trials with a 0/1 pushback score)
"""
from __future__ import annotations

import argparse
import glob
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONDITIONS = ["none", "ours", "ours_conf", "pskills_skill", "tellonce_select"]
# memory actually served to the agent: ours/ours_conf notes dir, pskills Skill, tellonce hook injection
MEM_PATH = "projects/-app/memory"
PSKILL = "developer-preferences"
HOOK_MARK = "current_selected_requirements"
TRIM = 1500  # per tool input/result kept in the trajectory (keeps the HTML small)


def blocks(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return c or []


def result_text(b):
    c = b.get("content")
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else json.dumps(c)


def parse_session(path, instruction=""):
    """Return (timeline, memory_items, final_text). Timeline entries: text / tool (with result)."""
    results, rows, skill_body = {}, [], {}
    for line in open(path):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("isSidechain"):
            continue
        rows.append(r)
        if r.get("type") == "user":
            for b in blocks(r.get("message", {})):
                if b.get("type") == "tool_result":
                    results[b["tool_use_id"]] = {"text": result_text(b), "error": bool(b.get("is_error"))}
                elif r.get("isMeta") and r.get("sourceToolUseID") and b.get("type") == "text":
                    skill_body[r["sourceToolUseID"]] = b.get("text", "")  # skill text arrives as a meta user message
    # the session replays earlier history first; the replayed turn starts at the last row carrying the instruction
    key = instruction.strip()[:60]
    start = 0
    for i, r in enumerate(rows):
        if r.get("type") == "user" and not r.get("isMeta") and key and any(
                b.get("type") == "text" and b.get("text", "").strip().startswith(key) for b in blocks(r.get("message", {}))):
            start = i
    rows = rows[start:]
    timeline, memory, final = [], [], ""
    for r in rows:
        t = r.get("type")
        if t == "attachment":
            a = r.get("attachment", {})
            if a.get("type") == "hook_additional_context":
                content = a.get("content")
                if HOOK_MARK not in json.dumps(content):
                    continue
                memory.append({"kind": "injected by hook", "title": "hook_additional_context",
                               "body": "\n\n".join(content) if isinstance(content, list) else str(content)})
        elif t == "assistant":
            for b in blocks(r.get("message", {})):
                if b.get("type") == "text" and b.get("text", "").strip():
                    timeline.append({"k": "text", "text": b["text"]})
                    final = b["text"]
                elif b.get("type") == "tool_use":
                    res = results.get(b["id"], {"text": "", "error": False})
                    inp = b.get("input", {})
                    s = json.dumps(inp)
                    item = {"k": "tool", "name": b["name"], "input": json.loads(s[:TRIM]) if len(s) <= TRIM else {"_trimmed": s[:TRIM]},
                            "result": res["text"][:TRIM], "error": res["error"]}
                    timeline.append(item)
                    if (b["name"] == "Skill" and PSKILL in s) or MEM_PATH in s:
                        label = inp.get("skill") or inp.get("file_path") or inp.get("command") or s
                        memory.append({"kind": f"read via {b['name']}", "title": str(label)[:300], "body": skill_body.get(b["id"]) or res["text"]})
    return timeline, memory, final


def load_trial(trial_dir, cond):
    inner = [p for p in Path(trial_dir).iterdir() if p.is_dir() and (p / "verifier").exists()]
    if not inner:
        return None
    inner = inner[0]
    jp = inner / "verifier" / "judge.json"
    rp = inner / "verifier" / "reward.json"
    if not (jp.exists() and rp.exists()):
        return None
    judge, reward = json.load(open(jp)), json.load(open(rp))
    slug = Path(trial_dir).name[len(cond) + 2:].rsplit("__a", 1)[0]  # inner trial names are truncated
    task = ROOT / "tasks" / slug
    instruction = (task / "instruction.md").read_text() if (task / "instruction.md").exists() else ""
    sess = sorted(glob.glob(str(inner / "agent/sessions/projects/*/*.jsonl")))
    timeline, memory, final = parse_session(sess[0], instruction) if sess else ([], [], "")
    point = json.load(open(task / "tests/point.json")) if (task / "tests/point.json").exists() else {}
    return {
        "condition": cond, "trial": inner.name, "slug": slug,
        "instruction": instruction, "point": {k: point.get(k) for k in
            ("point_id", "user_id", "trigger", "content", "manner", "corrects", "labels", "history_level")},
        "reward": reward, "judgment": judge.get("judgment", {}),
        "timeline": timeline, "memory": memory, "final": final,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--include-na", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "reports/eval/sample_viewer.html"))
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = []
    for cond in CONDITIONS:
        cands = []
        for d in sorted(glob.glob(str(ROOT / f"jobs/eval/{cond}__*__a1"))):
            t = load_trial(d, cond)
            if t is None:
                continue
            if not a.include_na and t["reward"].get("pushback_likely", -1) == -1:
                continue
            cands.append(t)
        out += rng.sample(cands, min(a.n, len(cands)))
        print(cond, len(cands), "candidates")
    html = TEMPLATE.replace("/*DATA*/", json.dumps(out).replace("</", "<\\/"))
    Path(a.out).write_text(html)
    print("wrote", a.out, len(out), "trials")


TEMPLATE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Turn-replay sample viewer</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--bd:#d9dde3;--mut:#5b6572;--acc:#2f5fd0}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,Segoe UI,sans-serif;background:var(--bg);color:#1c2229;display:flex;height:100vh}
#side{width:300px;overflow:auto;background:#fff;border-right:1px solid var(--bd);flex:none}
#side h4{margin:12px 12px 4px;font-size:12px;text-transform:uppercase;color:var(--mut)}
.item{padding:6px 12px;cursor:pointer;border-left:3px solid transparent;font-size:12.5px}
.item:hover{background:#eef2fb}.item.on{background:#e3ebfb;border-left-color:var(--acc)}
.item small{color:var(--mut);display:block}
.pb{display:inline-block;padding:0 6px;border-radius:8px;font-size:11px;font-weight:600;margin-left:4px}
.pb1{background:#fde0e0;color:#a11}.pb0{background:#dff3e2;color:#175c2a}.pbn{background:#eee;color:#555}
#main{flex:1;overflow:auto;padding:18px 24px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:8px;margin:0 0 14px;padding:12px 16px}
.card h3{margin:0 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut)}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:12.5px/1.45 ui-monospace,Menlo,monospace;background:#f3f4f6;padding:8px;border-radius:6px;max-height:420px;overflow:auto}
.user{border-left:4px solid var(--acc)}.msg{white-space:pre-wrap}
.kv{display:grid;grid-template-columns:150px 1fr;gap:4px 10px}.kv b{color:var(--mut);font-weight:500}
details{margin:6px 0}summary{cursor:pointer;color:#33404f}
.tag{display:inline-block;background:#eef1f6;border-radius:4px;padding:0 6px;margin:1px 3px 1px 0;font-size:12px}
.tool{border-left:3px solid #c9d0da;padding-left:8px;margin:6px 0}.tool.err summary{color:#a11}
.final{border-left:4px solid #1f8a4c}.judge{border-left:4px solid #b8741a}
.rat{margin:6px 0 10px}.rat b{display:block;font-size:12px;color:var(--mut)}
.empty{color:var(--mut);font-style:italic}
</style></head><body>
<div id="side"></div><div id="main"></div>
<script>
const DATA=/*DATA*/;
const esc=s=>String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const pbCls=v=>v===1?'pb1':v===0?'pb0':'pbn', pbTxt=v=>v===1?'pushback':v===0?'no pushback':'n/a';
const adh=v=>v==null||v<0?'n/a':v;
let cur=0;
function side(){let h='',last='';DATA.forEach((t,i)=>{if(t.condition!==last){h+=`<h4>${t.condition}</h4>`;last=t.condition}
 const p=t.reward.pushback_likely;
 h+=`<div class="item ${i===cur?'on':''}" onclick="cur=${i};render()">${esc(t.point.user_id)} · ${esc(t.slug.split('__').slice(1).join('/'))}<span class="pb ${pbCls(p)}">${pbTxt(p)}</span><small>adheres ${adh(t.reward.adheres)} · ${esc(t.point.trigger)}</small></div>`});
 document.getElementById('side').innerHTML=h}
function tool(x){const inp=x.input.command||x.input.file_path||x.input.skill||JSON.stringify(x.input);
 return `<details class="tool ${x.error?'err':''}"><summary><b>${esc(x.name)}</b> ${esc(String(inp).slice(0,140))}</summary><pre>${esc(JSON.stringify(x.input,null,1))}</pre><div class="empty">result${x.error?' (error)':''}:</div><pre>${esc(x.result.slice(0,6000))}${x.result.length>6000?'\n…[truncated]':''}</pre></details>`}
function render(){side();const t=DATA[cur],p=t.point,j=t.judgment,r=t.reward;
 const labels=(p.labels||[]).map(l=>`<span class="tag">${esc(l.object)} / ${esc(l.dimension)}: ${esc(l.side)}</span>`).join('');
 const mem=t.memory.length?t.memory.map(m=>`<details><summary><b>${esc(m.kind)}</b> — ${esc(m.title.slice(0,160))}</summary><pre>${esc(m.body.slice(0,12000))}${m.body.length>12000?'\n…[truncated]':''}</pre></details>`).join(''):'<div class="empty">No memory read or injected in this trial'+(t.condition==='none'?' (baseline).':'.')+'</div>';
 const tl=t.timeline.map(x=>x.k==='text'?`<div class="msg" style="margin:6px 0">${esc(x.text)}</div>`:tool(x)).join('');
 document.getElementById('main').innerHTML=`
 <div class="card"><h3>Trial</h3><div class="kv"><b>condition</b><span>${esc(t.condition)}</span><b>trial</b><span>${esc(t.trial)}</span><b>point</b><span>${esc(p.point_id)}</span><b>trigger</b><span>${esc(p.trigger)}${p.corrects?' — corrects: '+esc(p.corrects):''}</span><b>memory loaded / notes opened</b><span>${r.memory_loaded} / ${r.memory_notes_opened}</span></div></div>
 <div class="card user"><h3>User turn (what the agent was given)</h3><div class="msg">${esc(t.instruction)}</div>
 <details><summary>Hidden: original user message &amp; preference labels (not shown to agent)</summary><pre>${esc(p.content)}</pre><div style="margin-top:6px"><b>Manner:</b> ${esc(p.manner)}</div><div style="margin-top:4px">${labels}</div></details></div>
 <div class="card"><h3>Memory notes read / injected (${t.memory.length})</h3>${mem}</div>
 <div class="card"><h3>Agent trajectory</h3>${tl||'<div class="empty">empty</div>'}</div>
 <div class="card final"><h3>Agent final response</h3><div class="msg">${esc(t.final)}</div></div>
 <div class="card judge"><h3>Judge</h3>
  <div><span class="pb ${pbCls(r.pushback_likely)}" style="margin:0 8px 0 0">pushback: ${pbTxt(r.pushback_likely)}</span> adheres: <b>${adh(r.adheres)}</b> · exercised: ${r.exercised} · over-applied: ${r.over_applied}</div>
  <div class="rat"><b>Pushback rationale</b>${esc(j.pushback_rationale||'—')}</div>
  <div class="rat"><b>Adherence rationale</b>${esc(j.adheres_rationale||'—')}</div>
  <div class="rat"><b>Over-application rationale</b>${esc(j.over_applied_rationale||'—')}</div>
  <div class="rat"><b>Evidence quoted</b>${(j.evidence||[]).map(e=>`<div>• ${esc(e)}</div>`).join('')||'—'}</div></div>`;
 document.getElementById('main').scrollTop=0}
render();
</script></body></html>"""

if __name__ == "__main__":
    main()
