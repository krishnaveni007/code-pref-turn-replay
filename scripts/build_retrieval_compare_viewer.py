"""Side-by-side viewer: pushback, what was needed, and the memory each arm injected
(oracle_relabel | oracle_retrieval | oracle_retrieval_gen). Output: reports/eval/retrieval_exact_gen_viewer.html"""
import glob, html, json, sys
from pathlib import Path
sys.path.insert(0, "src")
from tre.judge import rubric as rb

R = json.load(open("reports/eval/relabel_eval_points.json"))
cat = json.load(open("jobs/eval_oracle/history_match_category.json"))
slugs = open("jobs/eval_oracle/slugs.txt").read().split()
_p2s = {json.load(open(f))["point_id"]: Path(f).parts[1] for f in glob.glob("tasks/*/tests/point.json")}
_keep = {_p2s[p] for p in open("jobs/eval_oracle/points_24.txt").read().split()}
slugs = [s for s in slugs if s in _keep]
ARMS = [("oracle_relabel", "Relabeled from the pushback (oracle)"),
        ("oracle_retrieval_exact", "History, exact phase + dimension, original rule"),
        ("oracle_retrieval_exact_gen", "History, exact phase + dimension, generalized rule")]
idx = {}
for c, _ in ARMS + [("oracle_retrieval", "")]:
    for m in glob.glob(f"cache/memory/{c}/*/meta.json"):
        idx[(c, json.load(open(m))["point_id"])] = m.replace("meta.json", "memory/MEMORY.md")
e = lambda s: html.escape(str(s))
def body(c, pid):
    p = idx.get((c, pid))
    t = Path(p).read_text() if p else "(not built)"
    lines = t.splitlines()
    i = next((k for k, l in enumerate(lines) if l.startswith("## ") or l.startswith("(no pref")), 0)
    return "\n".join(lines[i:]).strip()
P = json.load(open("reports/eval/pb_cov_all.json"))
def _load(log):
    o = {}
    for l in open(log):
        if l.startswith('{"trial"') and '"point_id"' in l:
            d = json.loads(l); o[_p2s[d["point_id"]]] = (d["pushback_likely"], d["memory_recall"])
    return o
SC = {c: _load(f"jobs/eval_oracle/run_{c}.log") for c, _ in ARMS}
SC["oracle_retrieval_exact_gen"].update(_load("jobs/eval_oracle/run_exact_gen_rest.log") if Path("jobs/eval_oracle/run_exact_gen_rest.log").exists() else {})
def sc(c, s):
    t = SC[c].get(s)
    return None if t is None or t[0] is None or t[0] < 0 else t
items = []
for s in slugs:
    v = R[s]; pid = v["point_id"]
    rub = json.load(open(rb.rubric_path(pid)))
    tgt = [(x["phase"], x["dimension"], x["side"]) for x in v["pipeline"]]
    why = ""
    if "(no preferences" in body("oracle_retrieval_exact_gen", pid):
        old = body("oracle_retrieval", pid)
        import re
        secs, cur = {}, None
        for l in old.splitlines():
            if l.startswith("## "): cur = l[3:]; secs[cur] = []
            elif cur and l.startswith("- **"):
                m = re.search(r"\*\*([^*]+)\*\* \[(?:high|medium)\]", l)
                if m: secs[cur].append(m.group(1))
        ph = [f"{k}: {', '.join(vs)}" for k, vs in secs.items() if vs]
        why = ("Labeler returned nothing for this pushback, so there is no target to retrieve." if not v["pipeline"] else
               "History never learned this dimension at this phase. Same dimension was learned in other phases only: " + ("; ".join(ph) or "none (or low confidence)"))
    items.append(dict(why=why, empty=bool(why), none=P.get(f"none__{s}", {}).get("pushback_likely"), sc={c: sc(c, s) for c, _ in ARMS}, slug=s, cat=cat[s].split(" (history")[0], msg=v["message"], need=rub["memory_needed"],
                      tgt=" | ".join("/".join(t) for t in tgt) or "(labeler returned nothing)",
                      arms={c: body(c, pid) for c, _ in ARMS}))
nav = "".join(f'<a href="#t{i}" data-c="{e(it["cat"])}">{i+1}. {e(it["slug"][:34])}<span>{e(it["cat"])}</span></a>' for i, it in enumerate(items))
cards = ""
for i, it in enumerate(items):
    def badge(c):
        if it["empty"] and c != "oracle_relabel": return ' <span class=b>not run: empty memory</span>'
        r = it["sc"][c]
        return ' <span class=b>pending</span>' if r is None else f' <span class=b>pushback {r[0]:.2f} &middot; coverage {r[1]:.2f}</span>'
    cols = "".join(f'<div class="col"><h4>{e(t)}{badge(c)}</h4><pre>{e(it["arms"][c])}</pre></div>' for c, t in ARMS)
    cards += (f'<section id="t{i}" data-c="{e(it["cat"])}"><h3>{i+1}. {e(it["slug"])} <em>{e(it["cat"])}</em></h3>'
              f'<div class="meta"><b>No-memory baseline pushback</b>: {it['none']:.2f}<br><b>Pushback</b>: {e(it["msg"][:700])}<br><b>Memory needed (rubric)</b>: {e(it["need"])}<br>'
              f'<b>Pushback label (phase / dimension / side)</b>: {e(it["tgt"])}{('<br><b style="color:#a00">Why the history columns are empty</b>: ' + e(it["why"])) if it["why"] else ""}</div><div class="cols">{cols}</div></section>')
import statistics as _st
_ne = [it for it in items if not it["empty"] and all(it["sc"][c] for c, _ in ARMS) and it["none"] is not None and it["none"] >= 0]
_sum = (f"<p><b>Turns with a note in the history arms and a score in every arm: {len(_ne)}</b> &mdash; mean pushback: none {_st.mean(i['none'] for i in _ne):.3f}"
        + "".join(f" &middot; {t} {_st.mean(i['sc'][c][0] for i in _ne):.3f}" for c, t in ARMS) + "</p>") if _ne else ""
cats = sorted({it["cat"] for it in items})
opts = "".join(f'<option>{e(c)}</option>' for c in cats)
out = f"""<!doctype html><meta charset=utf-8><title>Retrieval vs relabel memory</title><style>
body{{font:13px system-ui;margin:0;display:flex;color:#222}}nav{{width:300px;height:100vh;overflow:auto;position:sticky;top:0;border-right:1px solid #ddd;padding:8px;box-sizing:border-box}}
nav a{{display:block;padding:4px 6px;color:#222;text-decoration:none;border-radius:4px}}nav a:hover{{background:#eef}}nav a span{{display:block;font-size:11px;color:#777}}
main{{flex:1;padding:12px 18px;min-width:0}}section{{border:1px solid #ddd;border-radius:6px;margin-bottom:18px;padding:10px}}h3{{margin:0 0 6px;font-size:14px}}h3 em{{font-weight:400;color:#a60;font-size:12px;margin-left:8px}}
.meta{{background:#f7f7f2;padding:8px;border-radius:4px;line-height:1.5;margin-bottom:8px}}.cols{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}
.col h4{{margin:0 0 4px;font-size:12px;color:#555}}pre{{white-space:pre-wrap;word-break:break-word;background:#fbfbfb;border:1px solid #eee;border-radius:4px;padding:6px;margin:0;font:12px/1.45 ui-monospace,monospace}}
.col:nth-child(1) pre{{background:#f1f8f1}}.col:nth-child(3) pre{{background:#f4f4fc}}.col pre:empty,.col pre.e{{color:#a00}}.b{{font-weight:400;color:#06c;margin-left:6px}}select{{width:100%;margin-bottom:8px}}</style>
<nav><select id=f onchange="filt()"><option value="">all {len(items)} turns</option>{opts}</select>{nav}</nav>
<main>{_sum}<p>Green = what <code>oracle_relabel</code> injected (learned from the pushback itself). Middle and right: only the history cell at the pushback\'s exact phase and dimension (empty if history never learned it there); right has that cell\'s rule rewritten into one general rule. Same side as green = learned correctly; different side = learned the opposite.</p>{cards}</main>
<script>function filt(){{var v=document.getElementById('f').value;document.querySelectorAll('section,nav a').forEach(function(x){{x.style.display=(!v||x.dataset.c==v)?'':'none'}})}}</script>"""
Path("reports/eval/retrieval_exact_gen_viewer.html").write_text(out)
print(len(items), "turns,", len(out) // 1024, "KB")
