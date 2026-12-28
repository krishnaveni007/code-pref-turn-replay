"""Classify each rubric criterion of the ablation turns: history-supported / task-required / new from the correction."""
import json, sys, glob
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, "src")
from tre.aux import call_json
from tre.judge import rubric as rb
T = json.load(open("reports/eval/ablation_targets.json")); R = json.load(open("reports/eval/relabel_eval_points.json"))
groups = sys.argv[1].split(",") if len(sys.argv) > 1 else ["B_full_behaviour_only"]
msgs = json.load(open("reports/eval/ablation_history_messages.json")) if Path("reports/eval/ablation_history_messages.json").exists() else {}
PROMPT = """A coding agent was given this request by a developer (this is everything it saw about the task, plus the repository):
<request>
{inst}
</request>
The agent answered, and the developer then pushed back with:
<correction>
{corr}
</correction>
Earlier in the same developer's history (before this request) there is this statement. Its rule: "{rule}". Their words:
<history_statement>
{hist}
</history_statement>

Below are rubric criteria written from the correction. For EACH criterion decide which ONE class it belongs to:
- "task": the request the agent saw already explicitly required this behaviour, so failing it is a task-correctness failure, not a preference failure. Takes precedence over the other classes.
- "history": not required by the request, but following the history statement alone would have required this behaviour, so failing it means not following a known preference.
- "new": neither the request nor the history statement required it; the correction introduces it.
- "mixed": the criterion bundles parts that fall in different classes; then describe each part.
Be strict: "history" only if the history statement itself covers this specific behaviour (same action, same thing it applies to), not merely the same topic.

CRITERIA
{crit}

Answer one JSON object: {{"criteria": [{{"id": "c1", "class": "task|history|new|mixed", "task_quote": "<phrase of the request that requires it, or empty>", "history_covers": "<what the history statement covers of it, or empty>", "correction_adds": "<what the correction adds beyond request and history, or empty>", "reason": "<one sentence>"}}]}}"""
def one(t):
    pid = t["point_id"]; s = t["slug"]; rub = json.load(open(rb.rubric_path(pid)))
    inst = open(f"tasks/{s}/instruction.md").read()
    hist = (msgs.get(pid) or {}).get("text") or t["evidence"]
    crit = "\n".join(f'{c["id"]} [{c["kind"]}, {"required" if c["required"] else "optional"}, basis {c["basis"]}]: {c["text"]}' for c in rub["criteria"])
    o, _ = call_json(PROMPT.format(inst=inst[:2500], corr=R[s]["message"][:1500], rule=(t.get("rule") or ""), hist=hist[:2500], crit=crit))
    by = {c["id"]: c for c in o["criteria"]}
    return dict(point_id=pid, slug=s, group=t["group"], instruction=inst, correction=R[s]["message"], history_statement=hist, matched_evidence=t["evidence"],
                why_pushback=rub["why_pushback"], criteria=[{**c, **by.get(c["id"], {"class": "?"})} for c in rub["criteria"]])
rule = {m["slug"]: (m["best"] or {}).get("rule") for m in json.load(open("reports/eval/history_rule_match.json"))}
sel = [dict(t, rule=rule[t["slug"]]) for t in T.values() if t["group"] in groups]
with ThreadPoolExecutor(5) as ex: out = list(ex.map(one, sel))
prev = json.load(open("reports/eval/criteria_classification.json")) if Path("reports/eval/criteria_classification.json").exists() else {}
prev.update({o["point_id"]: o for o in out}); json.dump(prev, open("reports/eval/criteria_classification.json", "w"), indent=1)
import collections
print(len(out), "turns;", dict(collections.Counter(c["class"] for o in out for c in o["criteria"])))
for o in out:
    print(o["slug"][:34], [c["class"] for c in o["criteria"]])
