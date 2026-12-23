#!/usr/bin/env python3
"""Audit report for the points that are reliable in all five methods: per point the rubric, a verdict matrix
(criteria x methods), each method's pushback score, recall score and rationale. Writes inspect/audit_common.md
(participant text, gitignored)."""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONDS = ["none", "ours", "ours_conf", "pskills_skill", "tellonce_senselect"]
CONDS = ["none", "ours", "ours_conf", "pskills_skill", "tellonce_select"]
SYM = {"met": "M", "unmet": "X", "n/a": "-"}


def main() -> None:
    items = json.loads((ROOT / "reports/eval/reliable_trials.json").read_text())
    by = defaultdict(dict)
    for it in items:
        by[it["slug"]][it["condition"]] = it
    common = sorted(s for s, c in by.items() if len(c) == 5)
    md = [f"# Audit: {len(common)} points reliable in all five methods\n",
          "Matrix: M met, X unmet, - n/a. Columns: " + ", ".join(CONDS) + ".\n"]
    for slug in common:
        pj = json.loads((ROOT / "tasks" / slug / "tests" / "point.json").read_text())
        r = json.loads((ROOT / "rubrics" / (re.sub(r"[^A-Za-z0-9_.-]+", "_", pj["point_id"]) + ".json")).read_text())
        js = {c: json.loads((Path(by[slug][c]["trial"]) / "verifier" / "judge.json").read_text()) for c in CONDS}
        md += [f"\n---\n\n## {slug} ({pj['trigger']})\n",
               f"**Message the agent saw:** {(ROOT / 'tasks' / slug / 'instruction.md').read_text()[:500]!r}\n",
               f"**{'Pushback' if pj['trigger'] == 'correction' else 'Preference prose'}:** "
               f"{(pj.get('next_user_message') or pj['content'])[:500]!r}\n" if pj["trigger"] == "correction" else
               f"**Preference prose:** {r['memory_needed']!r}\n",
               f"**why_pushback:** {r['why_pushback']}\n", f"**memory_needed:** {r['memory_needed']}\n",
               f"review defects fixed: {[d['rule'] for d in r['review']['defects']]}\n", "| id | kind | req | " +
               " | ".join(c[:6] for c in CONDS) + " | text |", "|---|---|---|" + "---|" * len(CONDS) + "---|"]
        for c in r["criteria"]:
            row = []
            for k in CONDS:
                v = {x["id"]: x["verdict"] for x in js[k]["judgment"]["pushback_verdicts"]}.get(c["id"], "?")
                row.append(SYM.get(v, v))
            md.append(f"| {c['id']} | {c['kind']} | {'REQ' if c['required'] else 'opt'} | " + " | ".join(row) +
                      f" | {c['text'][:230]} |")
        md.append("")
        for k in CONDS:
            d = js[k]["judgment"]
            rc = d.get("recall") or {}
            md.append(f"- **{k}** pushback={d['pushback_likely']} old_adheres={d['adheres']} "
                      f"recall={rc.get('retrieved', 'n/a')} routes={rc.get('routes')} :: {rc.get('rationale', '')[:420]}")
        md.append("")
        for k in CONDS:
            d = js[k]["judgment"]
            md.append(f"  - {k} summary: {d.get('pushback_rationale', '')[:300]}")
    out = ROOT / "inspect" / "audit_common.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(md))
    print(out, len(common), len("\n".join(md)))


if __name__ == "__main__":
    main()
