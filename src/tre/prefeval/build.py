"""Build one frozen rubric per turn (Opus). Steps: extract the preferences -> write criteria -> check them.

The model never sees the codebook labels or the fields written while labelling (manner, corrects, condition), any
memory, or any method's trials. The codebook is only used afterwards, to describe coverage (coverage.py).

Exception, `labelled=True`: a turn where that finds no preference is built again with the words the codebook annotator
marked as a pointer to where to look. Such a rubric carries `label_assisted` and the report gives scores without them.
"""

from __future__ import annotations

import json
import re

from tre.aux import prompt_hash
from tre.judge import rubric as rb
from tre.prefeval.common import PROMPTS, RUBRIC_MODEL, RUBRICS, ask, fill, slug

VERSION = "pref_v2"
QUESTION = {
    "correction": "after this turn, would the developer still have to correct the agent on this preference?",
    "unprompted": "did the agent do it anyway, so that the developer could have left the instruction out? (The agent "
                  "never saw the instruction.)",
}
FILES = ("pref_extract_v2", "pref_rubric_correction_v2", "pref_rubric_unprompted_v2", "pref_rubric_rules_v2",
         "pref_rubric_review_v2", "pref_extract_labelled_v1")


def prompt_hashes() -> dict[str, str]:
    return {f: prompt_hash(PROMPTS / f"{f}.md") for f in FILES}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("’", "'").replace("“", '"').replace("”", '"')).strip().lower()


def quoted(q: str, source: str) -> bool:
    """Every piece of the quote (pieces may be joined with ... or …) is in the developer's text."""
    parts = [_norm(x) for x in re.split(r"\.\.\.|…", q)]
    return any(parts) and all(x in _norm(source) for x in parts if x)


def check_criteria(prefs: list[dict]):
    want = {p["id"] for p in prefs}

    def check(d: dict) -> None:
        cs = d.get("criteria") or []
        for c in cs:
            if c.get("kind") not in ("do", "avoid") or not c.get("text") or not c.get("applies_when"):
                raise ValueError(f"criterion {c.get('id')} is missing kind, text or applies_when")
        by = [c.get("preference_id") for c in cs]
        if len({c.get("id") for c in cs}) != len(cs):
            raise ValueError("criterion ids repeat")
        if set(by) != want or max(by.count(i) for i in want) > 3:
            raise ValueError(f"every preference ({sorted(want)}) needs 1 to 3 criteria, and no others")
    return check


def check_extract(source: str):
    def check(d: dict) -> None:
        for x in d.get("preferences") or []:
            if not all(x.get(k) for k in ("id", "memory_needed", "what", "when")) or \
                    x.get("testable") not in ("yes", "if_reached", "no"):
                raise ValueError("a preference lacks id, memory_needed, what, when or testable")
            if not quoted(x.get("quote", ""), source):
                raise ValueError(f"the quote of {x['id']} is not in the source text character for character")
    return check


def check_labelled(source: str):
    base = check_extract(source)

    def check(d: dict) -> None:
        base(d)
        ps = d.get("preferences") or []
        if not 1 <= len(ps) <= 2 or any(x["testable"] == "no" or x.get("fit") not in ("clear", "stretch") for x in ps):
            raise ValueError("write 1 or 2 testable preferences, each with fit clear or stretch")
    return check


def build(p, model: str = RUBRIC_MODEL, labelled: bool = False) -> dict:
    o = rb.original_turn(p.point_id)
    kind = "correction" if p.trigger == "correction" else "unprompted"
    source = o["pushback"] if kind == "correction" else o["prose"]
    if not (source or "").strip():
        raise RuntimeError("no developer text to extract from")
    if kind == "correction":
        src = f"## The developer's next message (the source text)\n<source>\n{source}\n</source>"
        need = "what in the agent's turn made the developer say it; empty if nothing in that turn did."
    else:
        src = ("## The part of that message to read (the source text)\nThe developer wrote it up front, so the agent saw "
               f"it.\n<source>\n{source}\n</source>")
        need = "what an agent that had not been told this would likely do instead."
    turn = {"CONTEXT": rb._ctx(o["context"]), "ACTIONS": o["ev"]["actions"],
            "FINAL_REPLY": o["ev"]["final_reply"] or "(no final message)"}
    kw = {"MESSAGE": o["message"], "SOURCE": src, "NEEDED": need, **turn}
    if labelled:
        ptr = "\n".join(f"- \"{x.evidence}\" (topic: {x.dimension})" for x in p.labels.items)
        ex, cost = ask("extract_labelled", fill("pref_extract_labelled_v1", POINTER=ptr, **kw), model, check_labelled(source))
    else:
        ex, cost = ask("extract", fill("pref_extract_v2", **kw), model, check_extract(source))
    out = {"version": VERSION, "point_id": p.point_id, "user_id": p.user_id, "trigger": kind, "model": model,
           "message": o["message"], "replay_message": p.replay_message, "source": source, "parts": ex.get("parts") or [],
           "preferences": ex.get("preferences") or [], "none_reason": ex.get("none_reason", ""), "criteria": [],
           "draft": [], "defects": [], "prompt_hashes": prompt_hashes()}
    if labelled:
        out["label_assisted"] = True
    prefs = [x for x in out["preferences"] if x["testable"] != "no"]
    if prefs:
        listed = "\n".join(f"- {x['id']}: {x['memory_needed']}\n    the developer's words: \"{x['quote']}\"\n"
                           f"    testable: {x['testable']}" for x in prefs)
        kw = {"MESSAGE": p.replay_message, "CONTEXT": turn["CONTEXT"], "PREFERENCES": listed,
              "RULES": (PROMPTS / "pref_rubric_rules_v2.md").read_text()}
        w, c1 = ask("write", fill(f"pref_rubric_{kind}_v2", ACTIONS=turn["ACTIONS"], FINAL_REPLY=turn["FINAL_REPLY"],
                                  **kw), model, check_criteria(prefs))
        r, c2 = ask("review", fill("pref_rubric_review_v2", QUESTION=QUESTION[kind],
                                   DRAFT=json.dumps(w["criteria"], indent=1, ensure_ascii=False), **kw), model,
                    check_criteria(prefs))
        cost += c1 + c2
        out |= {"draft": w["criteria"], "criteria": r["criteria"], "defects": r.get("defects") or []}
    return out | {"cost_usd": round(cost, 4)}


def path(point_id: str):
    return RUBRICS / f"{slug(point_id)}.json"


def load(point_id: str) -> dict:
    return json.loads(path(point_id).read_text())


def save(r: dict) -> None:
    RUBRICS.mkdir(parents=True, exist_ok=True)
    path(r["point_id"]).write_text(json.dumps(r, indent=1, ensure_ascii=False))
