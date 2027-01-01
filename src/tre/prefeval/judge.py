"""Judge one finished trial against the frozen rubric: pushback verdicts, and memory recall / precision.

The judge never sees the method, the model, the codebook labels or the original pushback. Reads of memory and skill
files are taken out of the action log. Results go to <trial>/verifier/pref_eval.json (participant text); `row` is the
numbers-only line for the shared report.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tre.aux import prompt_hash
from tre.judge import evidence
from tre.judge import rubric as rb
from tre.prefeval import units as un
from tre.prefeval.build import QUESTION
from tre.prefeval.common import JUDGE_MODEL, PROMPTS, ask, fill
from tre.prefeval.evidence import pref_lines
from tre.prefeval.share import digest

BATCH = 60
_MEM = re.compile(r"/projects/-app/memory|/memory/MEMORY\.md|/skills/developer-preferences|developer-preferences")


def judge_hashes() -> dict[str, str]:
    return {f: prompt_hash(PROMPTS / f"{f}.md") for f in ("pref_judge_v1", "pref_memory_v2")}


def blind(actions: str) -> str:
    """Drop the tool lines that read the method's memory or skill (an entry runs until the next "[...]" line)."""
    out, skip = [], False
    for ln in actions.split("\n"):
        if re.match(r"\[(agent says|tool|tool error|user/system message)\]", ln):
            skip = ln.startswith("[tool]") and bool(_MEM.search(ln))
        if not skip:
            out.append(ln)
    return "\n".join(out) or "(no actions)"


def tested(r: dict) -> list[dict]:
    have = {c["preference_id"] for c in r["criteria"]}
    return [p for p in r["preferences"] if p["id"] in have]


def judge_turn(r: dict, ev: dict, model: str = JUDGE_MODEL) -> tuple[dict, float]:
    crit = "\n".join(f"- {c['id']} (for {c['preference_id']}) {c['kind'].upper()}: {c['text']}\n    applies: {c['applies_when']}"
                     for c in r["criteria"])
    diff = (f"Changes to the repository in this turn:\n<diff_stat>\n{ev.get('diff_stat', '')}\n</diff_stat>\n"
            f"<diff>\n{ev['diff']}\n</diff>") if ev.get("diff") else "(No repository changes were recorded for this turn.)"
    q = QUESTION[r["trigger"]]

    def check(d: dict) -> None:
        if sorted(v["id"] for v in d["verdicts"]) != sorted(c["id"] for c in r["criteria"]) or \
                any(v["verdict"] not in ("met", "unmet", "not_reached") for v in d["verdicts"]):
            raise ValueError("one valid verdict per criterion")
        if not isinstance(d["unneeded_question"]["applies"], bool):
            raise ValueError("unneeded_question")
    return ask("judge", fill("pref_judge_v1", QUESTION=q, MESSAGE=r["replay_message"], CONTEXT=rb._ctx(ev.get("context", "")),
                             PREFERENCES="\n".join(f"- {p['id']}: {p['memory_needed']}" for p in tested(r)), CRITERIA=crit,
                             ACTIONS=blind(ev["actions"]), FINAL_REPLY=ev["final_reply"] or "(no final message)", DIFF=diff),
               model, check)


def preference_scores(r: dict, d: dict) -> dict[str, int | None]:
    """1 = the developer would not need to say it, 0 = they would, None = the turn never tested it."""
    v = {x["id"]: x["verdict"] for x in d["verdicts"]}
    out: dict[str, int | None] = {}
    for p in tested(r):
        got = [v[c["id"]] for c in r["criteria"] if c["preference_id"] == p["id"]]
        out[p["id"]] = None if set(got) == {"not_reached"} else int("unmet" not in got)
    return out


def mean(xs) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 4) if xs else None


def check_notes(d: dict, n: int, ids: set[str]) -> None:
    """A note may be listed once per preference it is about; an `applies` note is listed once and nowhere else."""
    if d["n_notes"] != n or any(not 1 <= int(x["n"]) <= n for x in d["notes"]):
        raise ValueError(f"there are {n} notes")
    seen: dict[int, list] = {}
    for x in d["notes"]:
        if x["group"] not in ("needed", "opposite", "applies") or \
                (x["group"] != "applies" and x.get("preference_id") not in ids):
            raise ValueError(f"note {x['n']}: bad group or preference_id")
        seen.setdefault(int(x["n"]), []).append(None if x["group"] == "applies" else x["preference_id"])
    for i, ps in seen.items():
        if len(set(ps)) != len(ps) or (None in ps and len(ps) > 1):
            raise ValueError(f"note {i}: list it at most once per preference, and an `applies` note only once")


def sort_units(r: dict, context: str, texts: list[str], model: str = JUDGE_MODEL) -> tuple[dict[str, list[dict]], float]:
    """{unit text: its matches} for every unit ([] = unrelated), in fixed batches (so the same store is judged once and
    cached). A unit about two preferences has two matches."""
    out, cost, ids = {}, 0.0, {p["id"] for p in tested(r)}
    for at in range(0, len(texts), BATCH):
        chunk = texts[at:at + BATCH]

        def check(d: dict, n: int = len(chunk)) -> None:  # noqa: B008 - binds this batch
            check_notes(d, n, ids)
        d, c = ask("memory", fill("pref_memory_v2", MESSAGE=r["replay_message"], CONTEXT=rb._ctx(context),
                                  PREFERENCES=pref_lines(tested(r)),
                                  UNITS="\n".join(f"{i}. {t[:900]}" for i, t in enumerate(chunk, 1))), model, check)
        cost += c
        out |= {t: [] for t in chunk}
        for x in d["notes"]:
            out[chunk[int(x["n"]) - 1]].append({k: x.get(k) for k in ("group", "preference_id", "what", "when", "why")})
    return out, cost


def recall(pref_id: str, got: list[dict]) -> float:
    """1 if one unit holds what and when; 0.5 if only the what; else 0 (an opposite note earns nothing)."""
    mine = [g for g in got if g["group"] == "needed" and g.get("preference_id") == pref_id and g.get("what")]
    return 1.0 if any(g.get("when") for g in mine) else 0.5 if mine else 0.0


def side(r: dict, groups: dict[str, list[dict]], texts: list[str]) -> dict:
    """Recall looks at every match; the counts behind precision count each unit once per group."""
    got, n = [m for t in texts for m in groups[t]], len(texts)
    has = [{m["group"] for m in groups[t]} for t in texts]
    c = {g: sum(g in h for h in has) for g in ("needed", "applies", "opposite")}
    return {"n_units": n, **{f"n_{k}": v for k, v in c.items()},
            "recall": {p["id"]: recall(p["id"], got) for p in tested(r)},
            "precision": round(c["needed"] / n, 4) if n else None,
            "precision_turn": round((c["needed"] + c["applies"]) / n, 4) if n else None}


def judge_memory(r: dict, cond: str, cond_dir: Path, trial: Path, context: str) -> tuple[dict, float]:
    st = list(dict.fromkeys(un.stored(cond, cond_dir)))
    de = un.delivered(cond, cond_dir, trial, r["replay_message"])
    groups, c1 = sort_units(r, context, st)
    more, c2 = sort_units(r, context, [t for t in de["units"] if t not in groups])
    groups |= more
    return {"stored": side(r, groups, st), "delivered": side(r, groups, de["units"]) |
            {"n_pointers": de["n_pointers"], "chars": de["chars"]},
            "units": [{"text": t, "stored": t in set(st), "delivered": t in set(de["units"]), "matches": g}
                      for t, g in groups.items()]}, c1 + c2


def judge_trial(trial: Path, r: dict, meta: dict, rubric_set: str) -> dict:
    ev = evidence.trial_turn(trial, r["replay_message"])
    d, cost = judge_turn(r, ev)
    ps = preference_scores(r, d)
    mem = None
    if meta["condition"] != "none":
        mem, c = judge_memory(r, meta["condition"], Path(meta["condition_dir"]), trial, ev.get("context", ""))
        cost += c
    out = {**meta, "point_id": r["point_id"], "user_id": r["user_id"], "trigger": r["trigger"], "rubric": digest(r),
           "rubric_set": rubric_set, "judge_model": JUDGE_MODEL, "judge_hashes": judge_hashes(), "preferences": ps,
           "score": mean(ps.values()), "judgment": d, "memory": mem, "cost_usd": round(cost, 4)}
    f = trial / "verifier" / "pref_eval.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    return out


def row(o: dict, r: dict) -> dict:
    """Numbers and ids only: safe to commit and merge."""
    lev = {k: v["level"] for k, v in ((r.get("earlier") or {}).get("by_preference") or {}).items()}
    keep = ("n_units", "n_needed", "n_applies", "n_opposite", "n_pointers", "chars", "recall", "precision", "precision_turn")
    return {**{k: o[k] for k in ("point_id", "trigger", "model", "condition", "attempt", "trial", "sandbox", "rubric",
                                 "rubric_set", "judge_model", "judge_hashes", "preferences", "score")},
            "earlier": {k: lev.get(k) for k in o["preferences"]},
            "unneeded_question": o["judgment"]["unneeded_question"]["applies"],
            "memory": {s: {k: v for k, v in o["memory"][s].items() if k in keep} for s in ("stored", "delivered")}
            if o["memory"] else None}
