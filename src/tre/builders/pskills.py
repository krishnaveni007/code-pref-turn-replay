"""pskills_skill: Personalized Skills (arXiv 2608.10319), OUR RE-IMPLEMENTATION (the paper released no code), delivered
as a Claude Code skill the agent may or may not load (the paper puts the skill into the prompt; see DESIGN §3b).

1. Bootstrap (deterministic): keyword rules (prompts/pskills_bootstrap_rules.py; the paper's patterns are not published)
   over the developer's earlier messages, plus a few representative messages the developer typed (`example_pool`)
   -> a draft SKILL.md (scope, communication, work style, follow-up handling, validation, commits, examples).
2. Refine: one aux-model call with the paper's published prompt, word for word (Figure 6; read from prompts/ when it
   is there, else from the copy scripts/fetch_pskills_prompt.py extracts into cache/) over the draft and the messages
   grouped by session -> the final SKILL.md. As in the paper, the two-session support rule and the sanitizing of
   examples are asked for in the prompt, not checked by code.
3. Two edits by code: the front matter is reset to ours (same skill name and description for every point, so loading
   does not depend on the refiner's wording), and lines naming an AI model are removed (the eval set has no turns that
   test a model preference).

Input: user messages of `history_before(point).turns` (same selection as `ours`: tre.builders.ours_label.messages).
Our users have far more history than the paper's (~12 sessions per developer): when the messages exceed CHAR_BUDGET,
every message is cut to the same length so the whole refinement prompt fits one call (recorded as
`per_message_cap`).

Versions 1 and 2 used our own refiner wording (prompts/pskills_refine_v1.md) and checked the two sessions in code.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from collections import defaultdict
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, Usage, call_text, prompt_hash
from tre.builders import ours_label
from tre.data.models import History, ReplayPoint

_NAME = "pskills_refine_2608.10319v3.md"  # in prompts/, else the local copy made by scripts/fetch_pskills_prompt.py
PROMPT = next((p for p in (config.REPO / "prompts" / _NAME, config.CACHE / "paper_prompts" / _NAME) if p.exists()),
              config.CACHE / "paper_prompts" / _NAME)
PROMPT_HASH = "99bfa28cf031"
RULES_FILE = config.REPO / "prompts" / "pskills_bootstrap_rules.py"
CHAR_BUDGET = 400_000  # whole refinement prompt, ~100k tokens
PREV = 120
SKILL_NAME = "developer-preferences"
DESCRIPTION = ("Personal working preferences of the developer you are working with: how they want you to communicate, "
               "work, handle their follow-ups and corrections, validate and commit. Use at the start of any task for "
               "this developer.")
SCOPE = ("These preferences adapt how the agent works with this developer. They never change the task: the developer's "
         "current request and the local repository always take precedence.")
HEADINGS = {"communication": "Communication", "work_style": "Work style", "follow_up": "Follow-up handling",
            "validation": "Validation", "commits": "Commits"}
EXAMPLES = "Representative examples"
N_EXAMPLES, EXAMPLE_LEN, RETRIES = 4, (15, 300), 3
# a rule that names an AI model (Codex and Copilot are left out: here they are review services, not model choices)
MODEL_NAME = re.compile(r"\b(opus|sonnet|haiku|fable|sol|astra|gpt[-\w.]*|gemini|claude (?=opus|sonnet|haiku|\d)|grok|"
                        r"llama|qwen|deepseek)\b", re.I)
# text the developer did not type as a message: slash commands, tags, tool / image markers, pasted documents, context
# continuations, plan hand-offs, prompts written for another agent
NOT_TYPED = re.compile(r"^\s*(/|<|\[|#|---|REDACTED\b|This session is being continued|Implement the following plan|"
                       r"Continue task #|Unknown skill|Base directory for this skill|Stop hook|"
                       r"You are (a|an|the|working|reviewing|implementing|cleanup)\b|In [/~]\S+/|Read-only\b)", re.I)
PASTED = re.compile(r"```|(^|\s)#{1,4} \S|"
                    r"(^|[\s`'\"(])(~|[A-Za-z]:)?[/\\](Users|home|tmp|var|private)[/\\]|\.jsonl\b", re.M)
FRONT = re.compile(r"\A---\n.*?\n---\n", re.S)


def template() -> str:
    if not PROMPT.exists():
        raise FileNotFoundError(f"{PROMPT} missing: run `uv run --with pypdf==7.4.2 python "
                                "scripts/fetch_pskills_prompt.py`")
    if prompt_hash(PROMPT) != PROMPT_HASH:
        raise RuntimeError(f"{PROMPT} differs from the text used so far ({PROMPT_HASH}): extract it again")
    return PROMPT.read_text()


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


def example_pool(msgs: list, rules) -> list:
    """N_EXAMPLES short messages the developer typed, from different sessions: most bootstrap-pattern hits first,
    latest first on ties, no repeated text."""
    pats = [pat for rs in rules.RULES.values() for pat, _ in rs]
    scored = []
    for i, m in enumerate(msgs):
        t = m.text.strip()
        if EXAMPLE_LEN[0] <= len(t) <= EXAMPLE_LEN[1] and not NOT_TYPED.match(t) and not PASTED.search(t):
            scored.append((-sum(bool(p.search(t)) for p in pats), -i, m))
    out, sessions, seen = [], set(), set()
    for _, _, m in sorted(scored, key=lambda x: x[:2]):
        norm = " ".join(m.text.lower().split())
        if norm in seen or m.session_id in sessions:
            continue
        seen.add(norm)
        sessions.add(m.session_id)
        out.append(m)
        if len(out) == N_EXAMPLES:
            break
    return out


def front_matter() -> str:
    return f"---\nname: {SKILL_NAME}\ndescription: {json.dumps(DESCRIPTION)}\n---\n"


def draft_skill(cands: dict[str, list[dict]], examples: list) -> str:
    lines = ["", "# Developer preferences", "", "## Scope", "", SCOPE]
    for sec, head in HEADINGS.items():
        if cands.get(sec):
            lines += ["", f"## {head}", ""] + [f"- {c['rule']}" for c in cands[sec]]
    if examples:
        lines += ["", f"## {EXAMPLES}", ""] + [f"- \"{' '.join(m.text.split())}\"" for m in examples]
    return front_matter() + "\n".join(lines) + "\n"


def parse_skill(text: str) -> str:
    """The SKILL.md in the refiner's reply (a surrounding code fence is dropped)."""
    t = text.strip()
    if m := re.match(r"^```\w*\n(.*)\n```$", t, re.S):
        t = m.group(1).strip()
    if not FRONT.match(t) or "\n## " not in t:
        raise ValueError(f"the refiner did not return a SKILL.md: {t[:80]!r}")
    return t + "\n"


def finish_skill(text: str) -> tuple[str, list[str]]:
    """Our front matter + the refined body without the list items that name an AI model (and sections left empty)."""
    kept, dropped = [], []
    for ln in FRONT.sub("", text, count=1).strip().splitlines():
        (dropped if re.match(r"\s*[-*] ", ln) and MODEL_NAME.search(ln) else kept).append(ln)
    body = "\n".join(kept)
    if dropped:
        body = re.sub(r"^#{2,3} [^\n]+\n\s*(?=#{2,3} |\Z)", "", body, flags=re.M)
    return front_matter() + "\n" + re.sub(r"\n{3,}", "\n\n", body).strip() + "\n", dropped


def skill_rules(skill: str) -> list[str]:
    """The list items of every section except the scope and the examples."""
    out, sec = [], ""
    for ln in FRONT.sub("", skill, count=1).splitlines():
        if ln.startswith("#"):
            sec = ln.lower()
        elif (m := re.match(r"\s*[-*] (.+)", ln)) and "scope" not in sec and "example" not in sec:
            out.append(m.group(1).strip())
    return out


class PSkills:
    method = "pskills_skill"
    version = "3"

    def key(self, point: ReplayPoint, history: History) -> str:
        msgs = ours_label.messages(history.turns)
        h = hashlib.sha256(f"{PROMPT_HASH}|{prompt_hash(RULES_FILE)}|{AUX_MODEL}|{CHAR_BUDGET}\n".encode())
        for m in msgs:
            h.update(f"{m.turn_id}|{m.timestamp}|{hashlib.sha1(m.text.encode()).hexdigest()}\n".encode())
        return h.hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        msgs = ours_label.messages(history.turns)
        late = [m.turn_id for m in msgs if m.timestamp >= point.turn_time.isoformat()]
        if late:
            raise AssertionError(f"{point.run_key}: messages at/after the cutoff reached the builder: {late[:3]}")
        tpl, rules = template(), _rules()
        cands, _ = rules.bootstrap([(m.turn_id, m.session_id, m.text) for m in msgs])
        by_s: dict[str, list] = defaultdict(list)
        for m in msgs:
            by_s[m.session_id].append(m)
        meta = {"n_messages": len(msgs), "n_sessions": len(by_s), "aux_model": AUX_MODEL,
                "aux_prompt_hash": PROMPT_HASH, "bootstrap_rules_hash": prompt_hash(RULES_FILE),
                "n_candidates": sum(len(v) for v in cands.values())}
        if not msgs:
            return {**meta, "n_rules": 0, "note": "no earlier messages: no skill installed"}
        examples = example_pool(msgs, rules)
        draft = draft_skill(cands, examples)

        def render(cap: int | None) -> str:
            blocks = []
            for i, (_, ms) in enumerate(sorted(by_s.items(), key=lambda kv: kv[1][0].timestamp)):
                lines = [f"### Session {i + 1} ({ms[0].timestamp[:10]})"]
                for j, m in enumerate(ms):
                    after = f" (after: \"{' '.join(m.prev_reply.split())[-PREV:]}\")" if m.prev_reply.strip() else ""
                    lines.append(f"[user turn {j + 1}]{after}\n{_clip(m.text, cap)}")
                blocks.append("\n\n".join(lines))
            fill = {"bootstrap_skill": draft.strip(), "n_sessions": str(len(by_s)), "n_turns": str(len(msgs)),
                    "session_block": "\n\n".join(blocks)}
            return re.sub(r"\{(bootstrap_skill|n_sessions|n_turns|session_block)\}", lambda m: fill[m.group(1)], tpl)

        # render(0) = everything but the message texts, with every cut marker counted
        cap = _cap([m.text for m in msgs], CHAR_BUDGET - len(render(0)))
        prompt = render(cap)
        usage, err = Usage(), None
        for _ in range(RETRIES):  # a reply that is not a SKILL.md is asked for again; every call's cost is counted
            text, u = call_text(prompt)
            usage.add(u)
            try:
                refined = parse_skill(text)
                break
            except ValueError as ex:
                err = ex
        else:
            raise RuntimeError(f"{point.run_key}: {err}")
        final, dropped = finish_skill(refined)
        skill = out / "skills" / SKILL_NAME
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(final)
        (out / "build_detail.json").write_text(json.dumps(
            {"candidates": cands, "examples": [m.turn_id for m in examples], "draft": draft, "refined": refined,
             "dropped_model_lines": dropped}, indent=1, ensure_ascii=False))
        kept = skill_rules(final)
        return {**meta, "n_rules": len(kept), "n_dropped_rules": len(dropped),
                "rule_words": sum(len(r.split()) for r in kept), "per_message_cap": cap, "prompt_chars": len(prompt),
                "aux_input_tokens": usage.input_tokens, "aux_output_tokens": usage.output_tokens,
                "aux_cost_usd": round(usage.cost_usd, 4), "aux_note": "one refinement call per (user, cutoff)"}
