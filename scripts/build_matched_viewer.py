#!/usr/bin/env python3
"""Viewer for the matched turns of the optimistic / minors-included set (every method has a pushback score on the turn).
Same layout as valid_turns_viewer.html; adherence dropped.

    python scripts/build_matched_viewer.py [--mode opt|pess] [--strict] [--out reports/eval/valid_turn_viewer_47.html]
"""
import argparse, glob, importlib.util, io, contextlib, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(Path(__file__).parent))
import build_reliable_viewer as brv  # noqa: E402
import build_sample_viewer as sv  # noqa: E402
import build_valid_viewer as bvv  # noqa: E402 (add_index: the auto-loaded MEMORY.md)
from tre.judge import rubric as rb  # noqa: E402
spec = importlib.util.spec_from_file_location("spc", ROOT / "scripts/subset_pb_cov.py")
spc = importlib.util.module_from_spec(spec)
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(spc)
C = spc.C
ap = argparse.ArgumentParser(); ap.add_argument("--mode", default="opt"); ap.add_argument("--strict", action="store_true")
ap.add_argument("--out", default=str(ROOT / "reports/eval/valid_turn_viewer_47.html")); a = ap.parse_args()
ok = ("ok",) if a.strict else ("ok", "minor")
T = [s for s in spc.slugs if all(spc.st(c, s, a.mode) in ok for c in C)]
M = [s for s in T if all(spc.pb(c, s) is not None for c in C)]
print(len(T), "valid turns;", len(M), "matched")
INLINE = "ours_conf_inline"
DIRS = ["jobs/eval_rerun2", "jobs/eval_rerun", "jobs/eval"]
def trial_dir(c, s):
    for D in DIRS:
        p = ROOT / D / f"{c}__{s}__a1"
        if p.exists() and any((q / "verifier/judge.json").exists() for q in p.iterdir() if q.is_dir()):
            return p
V = {}; [V.update(json.load(open(ROOT / "reports/eval" / f))) for f in ("replay_validity.json", "rerun_validity.json", "rerun2_validity.json")]
RA = json.load(open(ROOT / "reports/eval/reaudit_validity.json")); P = spc.P
out, rubrics = [], {}
for s in M:
    for c in C:
        d = trial_dir(c, s)
        t = sv.load_trial(str(d), c)
        k = f"{c}__{s}"; pc = P[k]
        t["reward"] = {**t["reward"], "pushback_likely": pc["pushback_likely"], "memory_recall": pc.get("retrieved") if c != "none" else -1}
        if pc.get("verdicts"):
            t["judgment"] = {**t["judgment"], "pushback_verdicts": pc["verdicts"], "pushback_rationale": pc.get("pushback_rationale"),
                             "recall": {"retrieved": pc.get("retrieved"), "relevant_sources": pc.get("relevant_sources") or [],
                                        "rationale": "(recall rationale not stored for this trial)", "routes": []}}
        t["judgment"]["pushback_breakdown"] = t["judgment"].get("pushback_breakdown") or {}
        h = V.get(k, {}); ra = RA.get(k)
        t["audit"] = {"haiku": {"v": h.get("verdict"), "s": h.get("severity"), "r": h.get("reason")} if h else None,
                      "sonnet": [{"v": x["verdict"], "s": x["severity"], "r": x["reason"]} for x in (ra["run1"], ra["run2"])] if ra else None,
                      "final": spc.st(c, s, a.mode), "dir": d.parent.name + "/" + d.name}
        t["source"] = d.parent.name
        pid = t["point"]["point_id"]; rp = rb.rubric_path(pid)
        if pid not in rubrics and rp.exists():
            x = json.loads(rp.read_text()); rubrics[pid] = {kk: x.get(kk) for kk in ("why_pushback", "criteria", "acceptable_alternatives", "memory_needed")}
        out.append(t)
    d = ROOT / "jobs/eval_inline47" / f"{INLINE}__{s}__a1"
    t = sv.load_trial(str(d), INLINE)
    t["judgment"]["pushback_breakdown"] = t["judgment"].get("pushback_breakdown") or {}
    bvv.add_index(t, str(d), INLINE)  # MEMORY.md the agent had in context from the start
    t["source"] = "jobs/eval_inline47"
    pid = t["point"]["point_id"]
    out.append(t)
tpl = brv.TEMPLATE
tpl = "\n".join(l for l in tpl.split("\n") if "Adherence rationale" not in l and "Over-application rationale" not in l and "adherence ·" not in l)
tpl = re.sub(r'<span class="pill \$\{adhCls\(.*?</span>', '', tpl, count=1, flags=re.S)
tpl = tpl.replace("<title>Valid turns by method</title>", f"<title>Matched turns ({len(M)}), {a.mode} {'strict' if a.strict else 'minors included'}</title>")
tpl = tpl.replace("<small>${DATA.filter(t=>t.condition===c).length}</small>",
  "<small>${DATA.filter(t=>t.condition===c).length} turns · pushback ${mean(c,'pushback_likely')}${c!=='none'?' · coverage '+mean(c,'memory_recall'):''}</small>")
tpl = tpl.replace("let cond=CONDS[0],cur=0;", "let cond=CONDS[0],cur=0;\nconst mean=(c,k)=>{const v=DATA.filter(t=>t.condition===c&&t.reward[k]!=null&&t.reward[k]>=0).map(t=>t.reward[k]);return v.length?(v.reduce((a,b)=>a+b,0)/v.length).toFixed(3):'n/a'};\nconst aud=x=>x?`<span class=\"pill ${x.v==='ok'?'good':x.s==='major'?'bad':'mid'}\">${esc(x.v)}/${esc(x.s)}</span> ${esc(x.r||'')}`:'<span class=\"empty\">no audit entry</span>';")
html = tpl.replace("/*DATA*/", json.dumps(out).replace("</", "<\\/")).replace("/*RUBRICS*/", json.dumps(rubrics).replace("</", "<\\/")) \
          .replace("/*NAMES*/", json.dumps({**brv.NAMES, INLINE: "ours_conf_inline"})).replace("/*CONDS*/", json.dumps(C + [INLINE]))
Path(a.out).write_text(html)
print("wrote", a.out, len(out), "trials", Path(a.out).stat().st_size // 1024, "KB")
