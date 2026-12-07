"""`pskills_skill` stage 1: rule-based bootstrap (OUR re-implementation; arXiv 2608.10319 does not publish its
patterns). Deterministic keyword rules over the developer's earlier messages, five areas as in the paper:
communication, work style, follow-up/correction handling, and (only when stated explicitly) validation and commits.

A candidate rule is emitted when its pattern matches at least MIN_HITS messages; the matching message ids are attached
as evidence. The refiner (prompts/pskills_refine_v1.md) keeps, revises or drops each candidate.
"""

from __future__ import annotations

import re

MIN_HITS = 2
SECTIONS = ("communication", "work_style", "follow_up", "validation", "commits")

_I = re.IGNORECASE
RULES: dict[str, list[tuple[re.Pattern, str]]] = {
    "communication": [
        (re.compile(r"\b(concise|brief(ly)?|shorter|too (long|verbose)|tl;?dr|less verbose)\b", _I),
         "Keep replies short and to the point."),
        (re.compile(r"\b(explain|why did you|walk me through|what does .* do)\b", _I),
         "Explain the reasoning behind changes when asked or when the change is not obvious."),
        (re.compile(r"\b(summar(y|ize|ise)|recap)\b", _I),
         "Give a short summary of what was done."),
        (re.compile(r"\b(table|bullet(s| points)?|markdown|format(ted)?)\b", _I),
         "Follow the developer's requested output format."),
        (re.compile(r"\b(don'?t|do not|stop) (apologi[sz]|say(ing)? sorry|praise)", _I),
         "Do not apologise or add filler."),
    ],
    "work_style": [
        (re.compile(r"\b(plan( first)?|investigate|look into|research|before (you )?(start|implement|change|edit))\b",
                    _I), "Investigate and plan before editing."),
        (re.compile(r"\b(don'?t|do not|never) (change|touch|modify|edit|delete|remove)\b", _I),
         "Keep changes within what was asked; do not touch unrelated code."),
        (re.compile(r"\b(simple|simpler|minimal|over-?engineer(ed|ing)?|keep it simple)\b", _I),
         "Prefer the simplest solution that works."),
        (re.compile(r"\b(ask me|check with me|confirm with me|let me (decide|know))\b", _I),
         "Ask the developer before making major decisions."),
        (re.compile(r"\b(one (step|thing) at a time|step by step|incremental(ly)?|small(er)? (steps|changes))\b", _I),
         "Work in small, incremental steps."),
        (re.compile(r"\b(use|prefer|instead of|rather than)\b.{0,40}\b(library|framework|tool|package|approach)\b",
                    _I), "Use the tools and approaches the developer names."),
    ],
    "follow_up": [
        (re.compile(r"^\s*(no[,.! ]|nope|wrong|that'?s not|not what|this is not|that is not)", _I),
         "When the developer says a result is wrong, re-read their request and fix that specific point."),
        (re.compile(r"\b(still|again)\b.{0,40}\b(fail(s|ing)?|broken|error|not work(ing)?|doesn'?t work)\b", _I),
         "Check that a fix actually works before reporting it as done."),
        (re.compile(r"^\s*(ok(ay)?|yes|yep|sure|go ahead|proceed|continue|do it|sounds good)\b", _I),
         "Treat a short approval as permission to continue with the proposed plan."),
        (re.compile(r"\b(revert|undo|roll ?back|put it back)\b", _I),
         "When asked to revert, restore the previous state exactly."),
    ],
    "validation": [
        (re.compile(r"\b((run|add|write|update) (the |some |unit )?tests?|pytest|npm (run )?test|jest|vitest|"
                    r"cargo test|go test)\b", _I), "Run or add tests to validate changes."),
        (re.compile(r"\b(lint|typecheck|type-check|tsc|ruff|eslint|mypy)\b", _I),
         "Run the linter / type checker before finishing."),
        (re.compile(r"\b((run|check|make sure) (the )?build|it (builds|compiles)|npm run build)\b", _I),
         "Make sure the project builds before finishing."),
    ],
    "commits": [
        (re.compile(r"\b(don'?t|do not|never) (commit|push)\b", _I), "Do not commit or push unless asked."),
        (re.compile(r"\b(commit (this|it|the|these|changes|now)|make a commit|git commit)\b", _I),
         "Commit when the developer asks, with a clear message."),
        (re.compile(r"\b(conventional commits?|commit message|co-authored)\b", _I),
         "Follow the developer's commit-message conventions."),
        (re.compile(r"\b(open|create|make) (a )?(pr|pull request)\b|\bgh pr\b", _I),
         "Open a pull request when the developer asks."),
    ],
}

EXAMPLE_LEN = (30, 300)
N_EXAMPLES = 4


def bootstrap(msgs: list[tuple[str, str, str]]) -> tuple[dict[str, list[dict]], list[str]]:
    """msgs = [(message id, session id, text)] in time order. Returns ({section: [{rule, evidence}]}, example ids)."""
    out: dict[str, list[dict]] = {s: [] for s in SECTIONS}
    hits_per_msg: dict[str, int] = {}
    for sec, rules in RULES.items():
        for pat, rule in rules:
            ev = [mid for mid, _, text in msgs if pat.search(text)]
            for mid in ev:
                hits_per_msg[mid] = hits_per_msg.get(mid, 0) + 1
            if len(ev) >= MIN_HITS:
                out[sec].append({"rule": rule, "evidence": ev[-8:]})
    # representative examples: short messages with the most pattern hits, distinct sessions, latest first on ties
    order = {mid: i for i, (mid, _, _) in enumerate(msgs)}
    cands = sorted((m for m in msgs if hits_per_msg.get(m[0]) and EXAMPLE_LEN[0] <= len(m[2]) <= EXAMPLE_LEN[1]),
                   key=lambda m: (-hits_per_msg[m[0]], -order[m[0]]))
    ex, seen = [], set()
    for mid, sid, _ in cands:
        if sid in seen:
            continue
        ex.append(mid)
        seen.add(sid)
        if len(ex) == N_EXAMPLES:
            break
    return out, ex
