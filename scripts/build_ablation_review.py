import glob, html, json, re, collections
from pathlib import Path
T = json.load(open("reports/eval/ablation_targets.json")); H = json.load(open("reports/eval/ablation_history_messages.json"))
C = json.load(open("reports/eval/criteria_classification.json")); R = json.load(open("reports/eval/relabel_eval_points.json"))
e = lambda s: html.escape(str(s))
def mem(c, pid):
    for m in glob.glob(f"cache/memory/{c}/*/meta.json"):
        if json.load(open(m))["point_id"] == pid: return open(m.replace("meta.json", "memory/MEMORY.md")).read(), json.load(open(m))
lines = lambda t: [l for l in t.splitlines() if l.startswith("- **")]
meta = {m: json.load(open(m)) for m in glob.glob("cache/memory/ours_conf_inline/*/meta.json")}
src = {json.load(open(m))["point_id"]: json.load(open(m))["source_build"] for m in meta}
rows = []
for pid, t in T.items():
    A, _ = mem("ours_conf_inline", pid); B, _ = mem("ablate_note", pid); S, sm = mem("ablate_statement", pid)
    cells = json.load(open(Path(src[pid]) / "cells.json")); c = cells[t["cell"]]
    bl = lines(B); al = lines(A)
    verb = all(l in A for l in bl)
    forced = (not c["specific"]) and (c["score"]["tier"] == "low" or c["score"]["side"] != t["side"])
    why = ""; inl_line = ""
    if not verb:
        if forced: why = "forced inclusion: the real method does not show this cell (" + ("low confidence" if c["score"]["tier"] == "low" else "side is not the winning side") + ")"
        elif c["specific"]: why = "project-rules cell: inline joins every rule of the cell on one line; the isolated note keeps only the matched rule"
        else:
            last = [r for r in c["records"] if r["side"] == c["score"]["side"]][-1]
            why = "matched statement is not the latest on its side: the line shows its rule, quote and date instead of the latest statement's"
        key = f"**{t['dimension']}**" if not c["specific"] else "**Project rules**"
        inl_line = next((l for l in al if key in l and (c["specific"] or f"**{t['side']}**" in l)), "(cell not shown in inline memory)")
    msg = H[pid]["text"]; clipped = len(msg) > 900
    ev_kept = True
    if clipped:
        kept = msg[:600] + msg[-250:]; ev_kept = " ".join(t["evidence"].split()) in " ".join(kept.split())
    rows.append(dict(pid=pid, slug=t["slug"], g=t["group"], verb=verb, forced=forced, why=why, b="\n".join(bl), inl=inl_line, n_msg=len(msg), clipped=clipped, ev_kept=ev_kept, msg=msg))
G = {"A_full_both_passes": "A (4)", "B_full_behaviour_only": "B (9)", "C_partial": "C (9)"}
cnt = collections.Counter((r["verb"], r["forced"]) for r in rows)
out = ["<!doctype html><meta charset=utf-8><title>Ablation review</title><style>body{font:13px system-ui;max-width:1250px;margin:16px auto;color:#222}table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ddd;padding:4px 8px;vertical-align:top;text-align:left}pre{white-space:pre-wrap;background:#fafafa;border:1px solid #eee;padding:6px;border-radius:4px;font:12px/1.45 ui-monospace,monospace;margin:4px 0}h2{margin-top:30px}h3{margin-bottom:4px}.bad{background:#fdeaea}.ok{background:#eef8ee}.c-history{background:#eef8ee}.c-task{background:#eef2fb}.c-new{background:#fff4e0}.c-mixed{background:#f6eefa}details{margin:4px 0}small{color:#666}</style>"]
out.append("<h1>Ablation review (nothing run yet)</h1><h2>1. Revised preference rubric</h2><p>Each rubric criterion is put in exactly one class, in this order of precedence:</p><ul><li><b class=c-task>task</b>: the request the agent saw already required it. Counts toward <i>task correctness</i>, not preference.</li><li><b class=c-history>history</b>: the request did not require it, but the matched historical statement does. <b>These are the only criteria in the historical-preference score</b> (did the agent violate the known preference, e.g. make an unnecessary edit).</li><li><b class=c-new>new</b>: only the correction introduces it. Scored separately (not a historical preference).</li><li><b class=c-mixed>mixed</b>: bundles several classes; to be split by hand before scoring.</li></ul><p>A turn with no <i>history</i> criterion is <b>N/A</b> for historical preference following. The same classification would be applied to all three arms, including the saved inline response (each arm's per-criterion verdicts are reused, so no re-judging of the agent runs). Classification is a single Sonnet pass per turn, not yet human-checked.</p>")
nb = [r for r in rows if not r["verb"]]
out.append(f"<h2>2. Is the isolated codebook line verbatim in the full inline memory?</h2><p><b>{sum(r['verb'] for r in rows)} of 22 verbatim</b>; {len(nb)} not: " + f"{sum(r['forced'] for r in rows)} forced inclusions, {sum(1 for r in nb if not r['forced'])} where choosing the matched statement changes the rendered line.</p><table><tr><th>#</th><th>turn</th><th>group</th><th>verbatim?</th><th>reason</th></tr>")
for i, r in enumerate(rows):
    out.append(f"<tr class={'ok' if r['verb'] else 'bad'}><td>{i+1}</td><td>{e(r['slug'][:40])}</td><td>{G[r['g']]}</td><td>{'yes' if r['verb'] else 'NO'}</td><td>{e(r['why'])}</td></tr>")
out.append("</table><h3>The lines that differ</h3>")
for r in nb:
    out.append(f"<details open><summary><b>{e(r['slug'])}</b> ({G[r['g']]}) &mdash; {e(r['why'])}</summary><b>Inline memory shows:</b><pre>{e(r['inl'])}</pre><b>Isolated note shows:</b><pre>{e(r['b'])}</pre></details>")
cl = [r for r in rows if r["clipped"]]
out.append(f"<h2>3. Original statement (arm C): clipping</h2><p>Arm C clips messages over 900 characters (first 600 + last 250). <b>{len(cl)} of 22 messages are clipped</b>: " + ("; ".join(f"{e(r['slug'][:32])} ({r['n_msg']} chars; the matched quote is {'kept' if r['ev_kept'] else '<b>REMOVED</b>'})" for r in cl) or "none") + ". The other 21 are shown in full. Lengths 34 to 837 characters.</p>")
for r in cl: out.append(f"<details><summary>Full message, {e(r['slug'])}</summary><pre>{e(r['msg'])}</pre></details>")
out.append("<h2>4. The 9 turns whose classification changed (first pass full, second pass partial)</h2><p>For each criterion: the historical statement, what the agent could see, and what the correction added. <b>What the agent saw</b> in every case = the request text below + the repository; arm A adds the full inline memory, B the isolated line, C the original statement.</p>")
for pid, o in C.items():
    cr = o["criteria"]; k = collections.Counter(c["class"] for c in cr)
    na = k["history"] == 0 and k["mixed"] == 0
    out.append(f"<h3>{e(o['slug'])}</h3><p>Classes: " + ", ".join(f"{n} {c}" for c, n in k.items()) + (" &mdash; <b>N/A for historical preference following</b> (no history-eligible criterion)" if na else f" &mdash; historical-preference score would use {k['history']} criteria" + (f" (+{k['mixed']} mixed to split)" if k['mixed'] else "")) + "</p>")
    out.append(f"<details open><summary><b>Historical statement</b> (matched: &ldquo;{e(o['matched_evidence'][:120])}&rdquo;)</summary><pre>{e(o['history_statement'])}</pre></details>")
    out.append(f"<details><summary><b>What the agent saw</b> (request, {len(o['instruction'])} chars)</summary><pre>{e(o['instruction'])}</pre></details>")
    out.append(f"<details open><summary><b>Later correction</b></summary><pre>{e(o['correction'])}</pre></details>")
    out.append("<table><tr><th>criterion</th><th>class</th><th>request already required</th><th>history covers</th><th>correction adds</th><th>reason</th></tr>")
    for c in cr:
        out.append(f"<tr class=c-{e(c['class'])}><td><b>{c['id']}</b> [{c['kind']}, {'required' if c['required'] else 'optional'}] {e(c['text'])}</td><td><b>{e(c['class'])}</b></td><td>{e(c.get('task_quote',''))}</td><td>{e(c.get('history_covers',''))}</td><td>{e(c.get('correction_adds',''))}</td><td>{e(c.get('reason',''))}</td></tr>")
    out.append("</table>")
Path("reports/eval/ablation_review.html").write_text("".join(out))
print("verbatim", sum(r["verb"] for r in rows), "/22; forced", [r["slug"][:30] for r in rows if r["forced"]], "; changed-by-quote", [r["slug"][:30] for r in nb if not r["forced"]])
print("clipped", [(r["slug"][:30], r["n_msg"], r["ev_kept"]) for r in cl])
