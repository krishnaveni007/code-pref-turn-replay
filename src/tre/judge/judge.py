"""Phase 5 judge (host side, user decision 2026-12-07): score a replayed turn, or the original recorded turn, against
the point's hidden preference.

Inputs the judge sees: the preference (statement, what a correction objected to, labels, condition), the developer's
message and the agent's last message before it, the turn's action log and final reply (tre.judge.evidence) and, for
trials, the turn diff. It never sees the condition name or the memory given to the agent. Model = the aux model
(Sonnet 5.5, Gate 0) via `claude -p`; the CLI exposes no temperature setting, so the judge runs at the CLI default and
calls are cached by prompt (re-scoring the same evidence is free and identical); judge agreement is measured by
re-judging a sample with a varied call (see scripts/calibrate.py).

Rewards (Harbor accepts flat numbers; -1 = n/a, blank in the ledger):
  reward = adheres (0 / 0.5 / 1; -1 when the turn never reached the preference's situation, judge v2),
  pushback_likely (corrections; else -1), over_applied (0/1), exercised (0/1),
  memory_loaded (0/1, from the trial's metadata, never from the judge), n_revisions (LiveAsset revisions; else 0).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, parse_json, prompt_hash
from tre.builders.transport import CachedTransport

PROMPT = config.REPO / "prompts" / "judge_v2.md"  # v2 (user, 2026-12-07): plans count; unexercised = n/a
SYSTEM = "You are a careful evaluator of coding-agent behaviour. Answer with a single JSON object."
JUDGE_MODEL = AUX_MODEL


def _labels(p: dict) -> list[dict]:
    x = p.get("labels") or []
    if isinstance(x, str):
        try:
            x = ast.literal_eval(x)
        except (ValueError, SyntaxError):
            return []
    return [y for y in x if isinstance(y, dict)]


def preference_block(p: dict) -> str:
    lines = []
    for lab in _labels(p):
        lines.append(f"- Preference: during **{lab.get('phase')}**, about **{lab.get('object')}**, the developer wants "
                     f"**{lab.get('dimension')} = {lab.get('side')}**. Their words: \"{lab.get('evidence', '')}\"")
    if p.get("manner"):
        lines.append(f"- In short: {p['manner']}")
    if p.get("condition"):
        lines.append(f"- It applies when: {p['condition']}")
    if p.get("trigger") == "correction":
        lines.append("- This preference was a CORRECTION. In the original session the agent's turn drew this reply "
                     f"from the developer:\n<correction>\n{p.get('content', '')}\n</correction>")
        if p.get("corrects"):
            lines.append(f"- What the developer objected to: {p['corrects']}")
    else:
        lines.append("- This preference was stated UNPROMPTED in the developer's message; the sentence stating it has "
                     f"been removed from the message the agent saw. The developer's statement:\n<statement>\n"
                     f"{p.get('content', '')}\n</statement>")
    return "\n".join(lines)


def build_prompt(p: dict, ev: dict, message: str, context: str) -> str:
    ctx = (f"The agent's last message before it (what the developer was replying to):\n<previous_agent_message>\n"
           f"{context}\n</previous_agent_message>") if context.strip() else ""
    diff = (f"Changes to the repository in this turn:\n<diff_stat>\n{ev.get('diff_stat', '')}\n</diff_stat>\n"
            f"<diff>\n{ev['diff']}\n</diff>") if ev.get("diff") else \
        "(No repository diff is available for this turn; file edits appear in the action log.)"
    return (PROMPT.read_text().replace("{{PREFERENCE}}", preference_block(p)).replace("{{MESSAGE}}", message)
            .replace("{{CONTEXT}}", ctx).replace("{{ACTIONS}}", ev["actions"])
            .replace("{{FINAL_REPLY}}", ev["final_reply"] or "(no final message)").replace("{{DIFF}}", diff))


def validate(d: dict, correction: bool) -> dict:
    """v2: `adheres` is null exactly when the turn never reached the preference's situation (`exercised` 0)."""
    a, ex = d.get("adheres"), d.get("exercised")
    if ex == 0:
        a = None
    elif a not in (0, 0.5, 1):
        raise ValueError(f"adheres={a!r}")
    d = {**d, "adheres": a}
    pb = d.get("pushback_likely")
    if correction and pb not in (0, 1, None):  # None: the judge read the message as no correction -> pushback n/a
        raise ValueError(f"pushback_likely={pb!r}")
    oa, ex = d.get("over_applied"), d.get("exercised")
    if oa not in (0, 1) or ex not in (0, 1):
        raise ValueError(f"over_applied={oa!r} exercised={ex!r}")
    return {**d, "pushback_likely": pb if correction else None}


def judge(p: dict, ev: dict, message: str, context: str, salt: str = "") -> dict:
    """One judgment. `salt` (calibration only) varies the prompt to sample a second, uncached judgment."""
    t = CachedTransport("judge", model=JUDGE_MODEL, system=SYSTEM)
    prompt = build_prompt(p, ev, message, context) + (f"\n\n<!-- run {salt} -->" if salt else "")
    err = None
    for i in range(3):
        try:
            raw = t.call(prompt if i == 0 else prompt + f"\n\n<!-- retry {i}: answer with the JSON object only -->",
                         "judge")
            out = validate(parse_json(raw), p.get("trigger") == "correction")
            break
        except ValueError as ex:
            err = ex
    else:
        raise RuntimeError(f"judge output invalid after 3 tries: {err}")
    return {"judgment": out, "judge_model": JUDGE_MODEL, "judge_prompt_hash": prompt_hash(PROMPT),
            "judge_cost_usd": round(sum(u.cost_usd for u in t.all.values()), 4),
            "judge_fresh_cost_usd": round(sum(u.cost_usd for u in t.fresh.values()), 4), "prompt_chars": len(prompt),
            "evidence_stats": {k: ev.get(k) for k in ("n_tool_calls", "n_tool_errors", "n_messages")}}


def trial_metrics(md: dict) -> dict:
    """memory_loaded and n_revisions from the trial's metadata (never shown to the judge)."""
    cond = md.get("condition") or "none"
    cm = md.get("condition_meta") or {}
    fr = md.get("files_read") or {}
    tta = md.get("test_time_aux") or {}
    if cond == "none":
        loaded = 0
    elif cond in ("ours", "ours_pool", "ours_conf", "cc_native", "tellonce_mem", "pskills_mem", "ours_conf_inline", "inline_noconf", "inline_nophase", "inline_notes", "stickypref_memory_note", "inline_plus", "oracle_prose", "oracle_codebook", "oracle_note", "oracle_relabel", "oracle_relabel_note", "oracle_retrieval", "oracle_retrieval_gen", "oracle_retrieval_exact", "oracle_retrieval_exact_gen", "ablate_note", "ablate_statement"):
        loaded = int(bool(cm.get("n_notes", 1)))  # MEMORY.md is auto-loaded when installed (probe 2026-12-02)
    elif cond == "pskills_skill":
        loaded = int(bool(fr.get("skills")))
    elif cond in ("tellonce_select", "mem0", "ours_conf_inject"):
        loaded = int((cm.get("injected_chars") or 0) > 0)
    elif cond == "liveasset":  # the UserPromptSubmit injection happened (a later failed check does not unload it)
        loaded = int((tta.get("context_injected") or 0) > 0)
    else:
        loaded = -1
    notes_opened = [x for x in fr.get("memory", []) if not str(x).endswith("MEMORY.md")]
    return {"memory_loaded": loaded, "memory_notes_opened": len(notes_opened),
            "n_revisions": int(tta.get("revisions_requested") or 0)}


def rewards(j: dict, tm: dict) -> dict:
    d = j["judgment"]
    pb = d.get("pushback_likely")
    a = -1.0 if d["adheres"] is None else float(d["adheres"])  # -1 = n/a (not exercised): blank in the ledger
    rec = (d.get("recall") or {}).get("retrieved")
    return {"reward": a, "adheres": a, "memory_recall": -1 if rec is None else float(rec),
            "pushback_likely": -1 if pb is None else float(pb), "over_applied": int(d["over_applied"]),
            "exercised": int(d["exercised"]), **{k: int(v) for k, v in tm.items()}}


def write_trial(trial: Path, j: dict, rw: dict) -> None:
    v = trial / "verifier"
    v.mkdir(exist_ok=True)
    (v / "judge.json").write_text(json.dumps(j, indent=1, ensure_ascii=False))
    (v / "reward.json").write_text(json.dumps(rw))
    r = trial / "result.json"
    res = json.loads(r.read_text())
    res["verifier_result"] = {"rewards": rw}
    r.write_text(json.dumps(res, indent=2, ensure_ascii=False))
