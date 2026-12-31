"""After the rubrics are built: does each cover at least one codebook dimension its turn was labelled with?

A description of the frozen set only. Nothing here goes back into a rubric or into the judge.
"""

from __future__ import annotations

from tre.prefeval.common import RUBRIC_MODEL, ask, fill


def check(p, r: dict, model: str = RUBRIC_MODEL) -> tuple[dict, float]:
    labels = [x.model_dump() for x in p.labels.items]
    prefs = [x for x in r["preferences"] if x["testable"] != "no"]
    base = {"point_id": p.point_id, "trigger": r["trigger"], "n_preferences": len(prefs),
            "label_assisted": bool(r.get("label_assisted"))}
    if not prefs or not labels:
        return {**base, "labels": [{k: x[k] for k in ("dimension", "side", "phase")} | {"covered_by": [], "why": "no preference"}
                                   for x in labels], "covered_dimensions": []}, 0.0

    def ok(d: dict) -> None:
        ids = {x["id"] for x in prefs}
        if sorted(x["n"] for x in d["labels"]) != list(range(1, len(labels) + 1)):
            raise ValueError("one answer per label")
        if any(set(x["covered_by"]) - ids for x in d["labels"]):
            raise ValueError("unknown preference id")
    d, cost = ask("coverage", fill(
        "pref_coverage_v1", SOURCE=r["source"], PREFERENCES="\n".join(f"- {x['id']}: {x['memory_needed']}" for x in prefs),
        LABELS="\n".join(f"{i}. dimension: {x['dimension']}; side: {x['side']}; object: {x['object']}; phase: {x['phase']}; "
                         f"words: \"{x['evidence']}\"" for i, x in enumerate(labels, 1))), model, ok)
    by = {x["n"]: x for x in d["labels"]}
    rows = [{k: x[k] for k in ("dimension", "side", "phase")} |
            {"covered_by": by[i]["covered_by"], "why": "" if by[i]["covered_by"] else by[i].get("why", "")}
            for i, x in enumerate(labels, 1)]
    return {**base, "labels": rows, "covered_dimensions": sorted({x["dimension"] for x in rows if x["covered_by"]})}, cost
