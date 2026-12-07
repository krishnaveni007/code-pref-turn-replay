"""pskills_skill: Personalized Skills (arXiv 2608.10319), OUR RE-IMPLEMENTATION (the paper released no code), delivered
as a Claude Code skill the agent may or may not load (the paper injects it into the prompt; see DESIGN §3b).

1. Bootstrap: deterministic keyword rules (prompts/pskills_bootstrap_rules.py) over the developer's earlier messages
   -> candidate rules with matching message ids, plus a few representative messages.
2. Refine: one aux-model call (prompts/pskills_refine_v1.md, our wording of the paper's refiner) over the candidates
   and the messages grouped by session -> rules with cited message ids.
3. Validate (deterministic): a rule survives only if its cited ids exist and span >= 2 sessions (paper's threshold).
4. Render skills/developer-preferences/SKILL.md (scope, five sections, representative examples).

Input: user messages of `history_before(point).turns` (same selection as `ours`: tre.builders.ours_label.messages).
Our users have far more history than the paper's (~12 sessions per developer): when the messages exceed CHAR_BUDGET,
every message is cut to the same length so the whole refinement prompt fits one call (recorded as
`per_message_cap`).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import defaultdict
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, call_json, prompt_hash
from tre.builders import ours_label
from tre.data.models import History, ReplayPoint

PROMPT = config.REPO / "prompts" / "pskills_refine_v1.md"
RULES_FILE = config.REPO / "prompts" / "pskills_bootstrap_rules.py"
CHAR_BUDGET = 400_000  # whole refinement prompt, ~100k tokens
PREV = 120
SKILL_NAME = "developer-preferences"
DESCRIPTION = ("Personal working preferences of the developer you are working with: how they want you to communicate, "
               "work, handle their follow-ups and corrections, validate and commit. Use at the start of any task for "
               "this developer.")
HEADINGS = {"communication": "Communication", "work_style": "Work style", "follow_up": "Follow-up handling",
            "validation": "Validation", "commits": "Commits"}
SYSTEM = "You refine personal skill files for coding agents. Answer with a single JSON object."


def _rules():
    spec = importlib.util.spec_from_file_location("pskills_bootstrap_rules", RULES_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cap(texts: list[str], budget: int) -> int | None:
    """Largest uniform per-message cap so that the clipped texts fit the budget (None = no cut needed)."""
    if sum(len(t) for t in texts) <= budget:
        return None
    lo, hi = 40, max(len(t) for t in texts)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sum(min(len(t), mid) for t in texts) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _clip(t: str, cap: int | None) -> str:
    return t if cap is None or len(t) <= cap else t[:cap] + " [...]"


class PSkills:
    method = "pskills_skill"
    version = "1"

    def key(self, point: ReplayPoint, history: History) -> str:
        msgs = ours_label.messages(history.turns)
        h = hashlib.sha256(f"{prompt_hash(PROMPT)}|{prompt_hash(RULES_FILE)}|{AUX_MODEL}|{CHAR_BUDGET}\n".encode())
        for m in msgs:
            h.update(f"{m.turn_id}|{m.timestamp}|{hashlib.sha1(m.text.encode()).hexdigest()}\n".encode())
        return h.hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        msgs = ours_label.messages(history.turns)
        late = [m.turn_id for m in msgs if m.timestamp >= point.turn_time.isoformat()]
        if late:
            raise AssertionError(f"{point.run_key}: messages at/after the cutoff reached the builder: {late[:3]}")
        ids = {m.turn_id: f"m{i + 1}" for i, m in enumerate(msgs)}
        sess = {ids[m.turn_id]: m.session_id for m in msgs}
        text = {ids[m.turn_id]: m.text for m in msgs}
        rules = _rules()
        cands, examples = rules.bootstrap([(ids[m.turn_id], m.session_id, m.text) for m in msgs])
        meta = {"n_messages": len(msgs), "n_sessions": len(set(sess.values())), "aux_model": AUX_MODEL,
                "aux_prompt_hash": prompt_hash(PROMPT), "bootstrap_rules_hash": prompt_hash(RULES_FILE),
                "n_candidates": sum(len(v) for v in cands.values())}
        if not msgs:
            return {**meta, "n_rules": 0, "note": "no earlier messages: no skill installed"}
        by_s: dict[str, list] = defaultdict(list)
        for m in msgs:
            by_s[m.session_id].append(m)
        cand_txt = "\n".join(f"- ({sec}) {c['rule']} [matched: {', '.join(c['evidence'])}]"
                             for sec, cs in cands.items() for c in cs) or "(none)"
        template = PROMPT.read_text().replace("{{CANDIDATES}}", cand_txt)

        def render(cap: int | None) -> str:
            blocks = []
            for i, (_, ms) in enumerate(sorted(by_s.items(), key=lambda kv: kv[1][0].timestamp)):
                lines = [f"## Session {i + 1} ({ms[0].timestamp[:10]})"]
                for m in ms:
                    after = f" (after: \"{' '.join(m.prev_reply.split())[-PREV:]}\")" if m.prev_reply.strip() else ""
                    lines.append(f"[{ids[m.turn_id]}]{after}\n{_clip(m.text, cap)}")
                blocks.append("\n\n".join(lines))
            return template.replace("{{MESSAGES}}", "\n\n".join(blocks))

        # render(0) = everything but the message texts, with every cut marker counted
        cap = _cap([m.text for m in msgs], CHAR_BUDGET - len(render(0)))
        prompt = render(cap)
        obj, usage = call_json(prompt, system=SYSTEM)
        kept: dict[str, list[dict]] = defaultdict(list)
        dropped = []
        for r in obj.get("rules") or []:
            sec, rule = str(r.get("section", "")), " ".join(str(r.get("rule", "")).split())
            ev = [e for e in (r.get("evidence") or []) if e in sess]
            why = ("unknown section" if sec not in HEADINGS else "empty rule" if not rule
                   else "fewer than 2 sessions" if len({sess[e] for e in ev}) < 2 else "")
            (dropped.append({**r, "why": why}) if why else kept[sec].append({"rule": rule, "evidence": ev}))
        n = sum(len(v) for v in kept.values())
        skill = out / "skills" / SKILL_NAME
        skill.mkdir(parents=True)
        lines = ["---", f"name: {SKILL_NAME}", f"description: {json.dumps(DESCRIPTION)}", "---", "",
                 "# Developer preferences", "", "## Scope", "",
                 " ".join(str(obj.get("scope") or "Any coding task for this developer.").split())]
        for sec, head in HEADINGS.items():
            if kept.get(sec):
                lines += ["", f"## {head}", ""] + [f"- {r['rule']}" for r in kept[sec]]
        if examples:
            lines += ["", "## Representative examples", "", "Messages this developer wrote in earlier sessions:", ""]
            lines += [f"- \"{' '.join(text[e].split())}\"" for e in examples]
        (skill / "SKILL.md").write_text("\n".join(lines) + "\n")
        (out / "build_detail.json").write_text(json.dumps(
            {"candidates": cands, "examples": examples, "kept": kept, "dropped": dropped,
             "message_ids": {v: k for k, v in ids.items()}}, indent=1, ensure_ascii=False))
        words = sum(len(r["rule"].split()) for v in kept.values() for r in v)
        return {**meta, "n_rules": n, "n_dropped_rules": len(dropped), "rule_words": words,
                "per_message_cap": cap, "prompt_chars": len(prompt), "aux_input_tokens": usage.input_tokens,
                "aux_output_tokens": usage.output_tokens, "aux_cost_usd": round(usage.cost_usd, 4),
                "aux_note": "one refinement call per (user, cutoff)"}
