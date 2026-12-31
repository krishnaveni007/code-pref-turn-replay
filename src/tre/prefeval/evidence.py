"""Which preferences had the developer already stated before the turn? (the turns where a memory could have helped)

Searches the user's earlier statements in the SWE-chat preference table: not any method's memory, so the answer is the
same for every method. Written into the frozen rubric as `earlier`.
"""

from __future__ import annotations

from tre.aux import prompt_hash
from tre.data import history_before, load_statements, load_turns
from tre.prefeval.common import PROMPTS, RUBRIC_MODEL, ask, fill

BATCH = 150


def pref_lines(prefs: list[dict]) -> str:
    return "\n".join(f"- {p['id']}: {p['memory_needed']}\n    what: {p['what']}\n    when: {p['when']}" for p in prefs)


def level(ms: list[dict]) -> str:
    """full: one earlier statement covers what and when; partial: what only; none."""
    same = [m for m in ms if m["direction"] == "same" and m["what"]]
    return "full" if any(m["when"] for m in same) else "partial" if same else "none"


def find(p, prefs: list[dict], model: str = RUBRIC_MODEL) -> tuple[dict, float]:
    if not prefs:
        return {}, 0.0
    st = history_before(p, load_statements(), load_turns([p.user_id])).statements
    ids, hits, cost = {x["id"] for x in prefs}, [], 0.0
    for at in range(0, len(st), BATCH):
        chunk = st[at:at + BATCH]

        def check(d: dict, n: int = len(chunk)) -> None:  # noqa: B008 - binds this batch
            for m in d["matches"]:
                if m["preference_id"] not in ids or m["direction"] not in ("same", "opposite") or \
                        not 1 <= int(m["n"]) <= n or not isinstance(m["what"], bool) or not isinstance(m["when"], bool):
                    raise ValueError(f"bad match {m}")
        lines = "\n".join(f"{i}. [{s.time:%Y-%m-%d}] {' '.join(s.content.split())[:600]}" for i, s in enumerate(chunk, 1))
        d, c = ask("history", fill("pref_history_v1", PREFERENCES=pref_lines(prefs), STATEMENTS=lines), model, check)
        cost += c
        hits += [{**m, "statement_id": chunk[int(m["n"]) - 1].statement_id,
                  "date": f"{chunk[int(m['n']) - 1].time:%Y-%m-%d}", "text": chunk[int(m["n"]) - 1].content[:600]}
                 for m in d["matches"]]
    out = {}
    for x in prefs:
        ms = [{k: v for k, v in m.items() if k not in ("n", "preference_id")} for m in hits if m["preference_id"] == x["id"]]
        out[x["id"]] = {"level": level(ms), "opposite": any(m["direction"] == "opposite" for m in ms), "matches": ms}
    return {"n_statements": len(st), "prompt_hash": prompt_hash(PROMPTS / "pref_history_v1.md"), "by_preference": out}, cost
