import glob, html, json, sys, statistics as st
from pathlib import Path
sys.path.insert(0, "src")
from tre.judge import rubric as rb
T = json.load(open("reports/eval/ablation_targets.json")); R = json.load(open("reports/eval/relabel_eval_points.json"))
M = {m["slug"]: m for m in json.load(open("reports/eval/history_rule_match.json"))}
P = json.load(open("reports/eval/pb_cov_all.json"))
p2s = {json.load(open(f))["point_id"]: Path(f).parts[1] for f in glob.glob("tasks/*/tests/point.json")}
ARMS = [("ours_conf_inline", "A. Full inline memory (real method)"), ("ablate_note", "B. Single matching codebook note"), ("ablate_statement", "C. Original statement alone")]
idx = {}
for c, _ in ARMS:
    for m in glob.glob(f"cache/memory/{c}/*/meta.json"): idx[(c, json.load(open(m))["point_id"])] = m.replace("meta.json", "memory/MEMORY.md")
def load(*logs):
    o = {}
    for lg in logs:
        if not Path(lg).exists(): continue
        for l in open(lg):
            if l.startswith('{"trial"') and '"point_id"' in l:
                d = json.loads(l)
                if d["pushback_likely"] is not None and d["pushback_likely"] >= 0: o[p2s[d["point_id"]]] = (d["pushback_likely"], d["memory_recall"])
    return o
SC = {"ours_conf_inline": load("jobs/eval_inline47/run.log"), "ablate_note": load("jobs/eval_oracle/run_ablate_note.log"), "ablate_statement": load("jobs/eval_oracle/run_ablate_statement.log")}
e = lambda s: html.escape(str(s))
def body(c, pid):
    p = idx.get((c, pid)); t = Path(p).read_text() if p else "(not built)"
    L = t.splitlines(); i = next((k for k, l in enumerate(L) if l.startswith("## ")), 0); return "\n".join(L[i:]).strip()
def nlines(t): return t.count("\n- ")+ (1 if t.startswith("- ") else 0)
items = []
for pid, t in T.items():
    s = t["slug"]; v = R[s]; rub = json.load(open(rb.rubric_path(pid)))
    items.append(dict(s=s, g=t["group"], t=t, msg=v["message"], ref=M[s]["ref"], need=rub["memory_needed"], none=P[f"none__{s}"]["pushback_likely"],
                      arms={c: body(c, pid) for c, _ in ARMS}, sc={c: SC[c].get(s) for c, _ in ARMS}))
items.sort(key=lambda i: (i["g"], i["s"]))
GL = {"A_full_both_passes": "A. Full match, both judge passes (4)", "B_full_behaviour_only": "B. Behaviour matches, situation specifics missing (9)", "C_partial": "C. Partial match (9)"}
def badge(it, c):
    r = it["sc"][c]; return ' <span class=b>pending</span>' if r is None else f' <span class=b>pushback {r[0]:.2f} &middot; coverage {r[1]:.2f}</span>'
nav = "".join(f'<a href="#t{i}" data-c="{e(it["g"])}">{i+1}. {e(it["s"][:34])}<span>{e(GL[it["g"]][:28])}</span></a>' for i, it in enumerate(items))
cards = ""
for i, it in enumerate(items):
    t = it["t"]
    cols = "".join(f'<div class="col"><h4>{e(tt)}{badge(it, c)}</h4><pre>{e(it["arms"][c])}</pre></div>' for c, tt in ARMS)
    cards += (f'<section id="t{i}" data-c="{e(it["g"])}"><h3>{i+1}. {e(it["s"])} <em>{e(GL[it["g"]])}</em></h3><div class="meta">'
              f'<b>No-memory pushback</b>: {it["none"]:.2f}<br><b>Pushback</b>: {e(it["msg"][:600])}<br><b>Reference rule (relabel)</b>: {e(it["ref"])}<br>'
              f'<b>Matched history statement</b> ({e(t["phase"])} / {e(t["dimension"])} / {e(t["side"])}; {e(t["where"])}): "{e(t["evidence"][:200])}"<br>'
              f'<b>Judge pass 2 ({t["judge2"]})</b>: {e(t["why2"])}</div><div class="cols">{cols}</div></section>')
def mean(g, c):
    X = [i for i in items if (g is None or i["g"] == g) and all(j["sc"][k] for k, _ in ARMS for j in [i])]
    return (len(X), st.mean(i["none"] for i in X), [st.mean(i["sc"][k][0] for i in X) for k, _ in ARMS]) if X else None
summ = ""
for g in [None, "A_full_both_passes", "B_full_behaviour_only", "C_partial"]:
    r = mean(g, None)
    if r: summ += f"<tr><td>{e(GL[g]) if g else 'All scored'}</td><td>{r[0]}</td><td>{r[1]:.2f}</td>" + "".join(f"<td>{x:.2f}</td>" for x in r[2]) + "</tr>"
summ = ("<table><tr><th>Group (turns scored in all 3 arms)</th><th>n</th><th>none</th><th>A inline</th><th>B note</th><th>C statement</th></tr>" + summ + "</table>") if summ else "<p><i>Scores appear here once the runs finish.</i></p>"
opts = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in GL.items())
out = f"""<!doctype html><meta charset=utf-8><title>History-statement ablation</title><style>
body{{font:13px system-ui;margin:0;display:flex;color:#222}}nav{{width:300px;height:100vh;overflow:auto;position:sticky;top:0;border-right:1px solid #ddd;padding:8px;box-sizing:border-box}}
nav a{{display:block;padding:4px 6px;color:#222;text-decoration:none;border-radius:4px}}nav a:hover{{background:#eef}}nav a span{{display:block;font-size:11px;color:#777}}
main{{flex:1;padding:12px 18px;min-width:0}}section{{border:1px solid #ddd;border-radius:6px;margin-bottom:18px;padding:10px}}h3{{margin:0 0 6px;font-size:14px}}h3 em{{font-weight:400;color:#a60;font-size:12px;margin-left:8px}}
.meta{{background:#f7f7f2;padding:8px;border-radius:4px;line-height:1.5;margin-bottom:8px}}.cols{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.col h4{{margin:0 0 4px;font-size:12px;color:#555}}pre{{white-space:pre-wrap;word-break:break-word;background:#fbfbfb;border:1px solid #eee;border-radius:4px;padding:6px;margin:0;font:12px/1.45 ui-monospace,monospace;max-height:420px;overflow:auto}}
.col:nth-child(2) pre{{background:#f1f8f1}}.col:nth-child(3) pre{{background:#f4f4fc}}.b{{font-weight:400;color:#06c;margin-left:6px}}select{{width:100%;margin-bottom:8px}}
table{{border-collapse:collapse;margin-bottom:10px}}td,th{{border:1px solid #ddd;padding:3px 8px;text-align:left}}</style>
<nav><select id=f onchange="filt()"><option value="">all {len(items)} turns</option>{opts}</select>{nav}</nav>
<main><p>Same turns, same MEMORY.md placement. A = the user's whole inline memory. B = one inline line for the matched history statement only (its rule sentence, side, tier and quote). C = the developer's original message alone, no codebook fields. No pushback text is in any memory.</p>{summ}{cards}</main>
<script>function filt(){{var v=document.getElementById('f').value;document.querySelectorAll('section,nav a').forEach(function(x){{x.style.display=(!v||x.dataset.c==v)?'':'none'}})}}</script>"""
Path("reports/eval/ablation_viewer.html").write_text(out); print(len(items), "turns")
