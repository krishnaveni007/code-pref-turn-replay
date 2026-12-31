"""Tables from the numbers-only rows. Corrections and unprompted turns are never pooled.

Order of averaging: attempts within a turn, then turns. User level: turns within a user, then users. Intervals resample
users (turns of one developer are not independent).
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from tre.prefeval.judge import mean

NAME = {"correction": "pushback avoided", "unprompted": "reminder spared"}


def ci(by_user: dict[str, list[float]], user_level: bool = False, n: int = 5000, seed: int = 0) -> list[float] | None:
    us = [np.array(v, float) for _, v in sorted(by_user.items()) if v]
    if len(us) < 3:
        return None
    s, k = np.array([u.sum() for u in us]), np.array([len(u) for u in us])
    i = np.random.default_rng(seed).integers(0, len(us), (n, len(us)))
    b = (s / k)[i].mean(1) if user_level else s[i].sum(1) / k[i].sum(1)
    return [round(float(x), 3) for x in np.percentile(b, [2.5, 97.5])]


def _in_turn(vals: dict[str, float | None], keep) -> float | None:
    return mean([v for k, v in vals.items() if keep(k)])


def turn_values(rows: list[dict]) -> dict[str, float | None]:
    """One turn under one condition, averaged over its attempts."""
    def avg(f):
        return mean([f(r) for r in rows])

    def had(r):  # memory metrics count preferences the developer had stated before, wholly or in part
        return lambda k: r["earlier"].get(k) in ("full", "partial")
    m = [r for r in rows if r["memory"]]

    def mem(f):
        return mean([f(r) for r in m])
    return {
        "score": avg(lambda r: r["score"]),
        "unneeded_question": avg(lambda r: float(r["unneeded_question"])),
        "not_tested": avg(lambda r: float(r["score"] is None)),
        "stored_recall": mem(lambda r: _in_turn(r["memory"]["stored"]["recall"], had(r))),
        "delivered_recall": mem(lambda r: _in_turn(r["memory"]["delivered"]["recall"], had(r))),
        "stored_precision": mem(lambda r: r["memory"]["stored"]["precision"]),
        "delivered_precision": mem(lambda r: r["memory"]["delivered"]["precision"]),
        "stored_precision_turn": mem(lambda r: r["memory"]["stored"]["precision_turn"]),
        "delivered_precision_turn": mem(lambda r: r["memory"]["delivered"]["precision_turn"]),
        "nothing_delivered": mem(lambda r: float(r["memory"]["delivered"]["n_units"] == 0)),
        "misleading": mem(lambda r: float(r["memory"]["delivered"]["n_opposite"] > 0)),
        "followed_when_delivered": mem(lambda r: _in_turn(
            r["preferences"], lambda k: r["memory"]["delivered"]["recall"].get(k) == 1)),
        "delivered_units": mem(lambda r: float(r["memory"]["delivered"]["n_units"])),
        "delivered_tokens": mem(lambda r: r["memory"]["delivered"]["chars"] / 4),
    }


def check_rows(rows: list[dict], rubric_set: str) -> list[dict]:
    """One row per (model, condition, turn, attempt), all from the frozen rubrics and one judge."""
    if other := {r["rubric_set"] for r in rows} - {rubric_set}:
        raise SystemExit(f"rows judged with another rubric set {sorted(other)}; the frozen one is {rubric_set}. Re-judge them.")
    if len({(r["judge_model"], str(sorted(r["judge_hashes"].items()))) for r in rows}) > 1:
        raise SystemExit("rows come from different judge prompts or models: pull the same version and re-judge")
    seen: dict[tuple, dict] = {}
    for r in rows:
        k = (r["model"], r["condition"], r["point_id"], r["attempt"])
        if k in seen and seen[k]["trial"] != r["trial"]:
            raise SystemExit(f"two trials for {k}: {seen[k]['trial']} and {r['trial']}. Drop one with --exclude-run.")
        seen[k] = r
    return list(seen.values())


def table(rows: list[dict], user: dict[str, str], matched: bool = False, assisted: frozenset | set = frozenset()) -> list[dict]:
    """`assisted`: turns whose rubric was found with the codebook labels; `core` is the score without them."""
    out = []
    for model in sorted({r["model"] for r in rows}):
        for trig in ("correction", "unprompted"):
            cell: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
            for r in rows:
                if r["model"] == model and r["trigger"] == trig:
                    cell[r["condition"]][r["point_id"]].append(r)
            vals = {c: {i: turn_values(rs) for i, rs in ps.items()} for c, ps in cell.items()}
            if matched and vals:
                common = set.intersection(*({i for i, v in ps.items() if v["score"] is not None} for ps in vals.values()))
                vals = {c: {i: v for i, v in ps.items() if i in common} for c, ps in vals.items()}
            for c in sorted(vals, key=lambda c: (c != "none", c)):
                ps, by, d_by = vals[c], defaultdict(list), defaultdict(list)
                for i, v in ps.items():
                    if v["score"] is not None:
                        by[user[i]].append(v["score"])
                core = [v["score"] for i, v in ps.items() if v["score"] is not None and i not in assisted]
                res = {"model": model, "trigger": trig, "condition": c, "metric": NAME[trig], "n_turns": len(ps),
                       "n_scored": sum(map(len, by.values())), "n_users": len(by),
                       "score": mean([x for v in by.values() for x in v]), "score_ci": ci(by),
                       "core": mean(core), "core_n": len(core),
                       "user_level": mean([mean(v) for v in by.values()]), "user_level_ci": ci(by, user_level=True),
                       "per_user": {u: {"score": mean(v), "n": len(v)} for u, v in sorted(by.items())}}
                for k in next(iter(ps.values()), {}):
                    if k != "score":
                        res[k] = mean([v[k] for v in ps.values()])
                        res[f"{k}_n"] = sum(v[k] is not None for v in ps.values())
                if c != "none" and "none" in vals:
                    both = [i for i in ps if ps[i]["score"] is not None and (vals["none"].get(i) or {}).get("score") is not None]
                    diff = {i: ps[i]["score"] - vals["none"][i]["score"] for i in both}
                    for i, x in diff.items():
                        d_by[user[i]].append(x)
                    boxes = {i: {r["sandbox"] for r in cell[c][i]} | {r["sandbox"] for r in cell["none"][i]} for i in both}
                    res["vs_none"] = {"n": len(both), "diff": mean(diff.values()), "ci": ci(d_by),
                                      "helped": mean([float(x > 0) for x in diff.values()]),
                                      "hurt": mean([float(x < 0) for x in diff.values()]),
                                      "n_other_sandbox": sum(len(b) > 1 for b in boxes.values())}
                out.append(res)
    return out


def _f(x, pct=False) -> str:
    return "" if x is None else f"{100 * x:.0f}%" if pct else f"{x:.2f}"


def markdown(tab: list[dict], codes: dict[str, str]) -> str:
    out = ["# Preference eval", "", "Scores run from 0 to 1; higher is better. Intervals are 95%, resampling developers."]
    for model in dict.fromkeys(t["model"] for t in tab):
        for trig in ("correction", "unprompted"):
            ts = [t for t in tab if t["model"] == model and t["trigger"] == trig]
            if not ts:
                continue
            out += ["", f"## {model}: {trig} turns", "",
                    f"| method | {NAME[trig]} | 95% CI | turns scored | without label-assisted | per developer | vs none | helped / hurt | unneeded questions | not tested |",
                    "|---|---|---|---|---|---|---|---|---|---|"]
            for t in ts:
                v = t.get("vs_none")
                vs = f"{v['diff']:+.2f} {v['ci'] or ''} (n={v['n']})" if v and v["n"] else ""
                hh = f"{_f(v['helped'], True)} / {_f(v['hurt'], True)}" if v and v["n"] else ""
                out.append(f"| {t['condition']} | {_f(t['score'])} | {t['score_ci'] or ''} | {t['n_scored']} of {t['n_turns']} | {_f(t['core'])} (n={t['core_n']}) | "
                           f"{_f(t['user_level'])} ({t['n_users']}) | {vs} | {hh} | {_f(t.get('unneeded_question'), True)} | "
                           f"{_f(t.get('not_tested'), True)} |")
            if warn := [t["condition"] for t in ts if (t.get("vs_none") or {}).get("n_other_sandbox")]:
                out += ["", f"Some turns of {', '.join(warn)} ran in a different sandbox build than `none`."]
            mem = [t for t in ts if t["condition"] != "none"]
            if mem:
                out += ["", "| method | stored recall | delivered recall | delivered precision | stored precision | relevant to turn (delivered) | "
                        "followed when delivered | misleading | nothing delivered | tokens |", "|---|---|---|---|---|---|---|---|---|---|"]
                for t in mem:
                    def n(k, t=t):
                        return f"{_f(t.get(k))} (n={t.get(k + '_n', 0)})" if t.get(k) is not None else ""
                    out.append(f"| {t['condition']} | {n('stored_recall')} | {n('delivered_recall')} | {n('delivered_precision')} | "
                               f"{n('stored_precision')} | {n('delivered_precision_turn')} | {n('followed_when_delivered')} | "
                               f"{_f(t.get('misleading'), True)} | {_f(t.get('nothing_delivered'), True)} | {t.get('delivered_tokens') or 0:.0f} |")
            us = sorted({u for t in ts for u in t["per_user"]}, key=lambda u: codes[u])
            out += ["", "Per developer (turns):", "", "| developer | " + " | ".join(t["condition"] for t in ts) + " |",
                    "|---|" + "---|" * len(ts)]
            out += [f"| {codes[u]} | " + " | ".join(
                f"{_f(t['per_user'][u]['score'])} ({t['per_user'][u]['n']})" if u in t["per_user"] else "" for t in ts) + " |" for u in us]
    return "\n".join(out) + "\n"
