"""Memory format of `ours_conf` (docs/OURS_CONF.md): the `ours` layout with the stability classes replaced by a
per-user confidence. tre.builders.memory_format is not changed; its phase and dimension wording is reused.

For a (phase, dimension) cell, each side s the user has stated gets
    p_hat = (ALPHA * conf(cell, s) + k) / (ALPHA + n)
with n = the user's earlier statements in the cell (one per message), k = how many of them take s, and conf = the
population confidence of s (confidence_table.csv, training users, written by scripts/confidence_table.py). The side
with the highest p_hat is used (tie: the most recently stated one) and its tier decides the note:
    high   p_hat >= 0.80   installed: apply directly
    medium p_hat >= 0.65   installed: apply and state the basis in one sentence
    low    otherwise       written to not_installed/, not loaded
If the latest side the user stated has no population confidence, the cell is installed as medium with that latest
side (the rule `ours` uses for cells outside its table) and counted in `n_no_conf`. Specific rule: one medium note
per phase, as in `ours`. Notes show how often and when the side was stated and the latest quote, never a number;
n, k, conf and p_hat go to the returned dict (meta.json, which is not copied into the container).

A record: {time (iso), turn_number, trigger, side, object, evidence, condition, id[, rule]}; `id` names the message,
and only the first record of a message in a cell is counted.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, OrderedDict, defaultdict
from functools import cache
from pathlib import Path

from tre.builders.memory_format import (
    NEUTRAL,
    PHASE_WHEN,
    PHASES,
    STABLE,
    _codebook,
    _plural,
    _rec_line,
    _slug,
    dim_trigger,
)

TABLE = Path(__file__).with_name("confidence_table.csv")
TABLE_DIM = TABLE.with_name("confidence_table_dim.csv")  # phases merged; only the no-phase ablation reads it
ALPHA = 3.0
HIGH, MEDIUM = 0.80, 0.65
LOW = ("Not loaded. This developer's requests on this decision are not consistent enough to apply from memory: "
       "follow an explicit instruction in the current request, otherwise ask.")


@cache
def table() -> dict[tuple[str, str, str], float]:
    with TABLE.open(newline="") as f:
        return {(r["phase"], r["dimension"], r["side"]): float(r["confidence"]) for r in csv.DictReader(f)}


@cache
def table_dim() -> dict[tuple[str, str, str], float]:
    with TABLE_DIM.open(newline="") as f:
        return {("", r["dimension"], r["side"]): float(r["confidence"]) for r in csv.DictReader(f)}


def table_hash() -> str:
    return hashlib.sha256(TABLE.read_bytes()).hexdigest()[:12]


def tier(p: float) -> str:
    return "high" if p >= HIGH - 1e-9 else "medium" if p >= MEDIUM - 1e-9 else "low"


def p_hat(conf: float, k: int, n: int) -> float:
    return (ALPHA * conf + k) / (ALPHA + n)


def sequence(recs: list[dict]) -> list[dict]:
    """The cell's records in time order, one per message (the first label of a message in the cell)."""
    seen, out = set(), []
    for r in recs:
        if r["id"] not in seen and r["side"] not in ("", "as stated"):
            seen.add(r["id"])
            out.append(r)
    return sorted(out, key=lambda r: (r["time"], r.get("turn_number", 0)))  # stable: ties keep the input order


def score(phase: str, dim: str, seq: list[dict], conf: dict | None = None) -> dict:
    """Side, tier and the numbers behind them for one cell. `seq` comes from `sequence`; `conf`: another table."""
    conf, n, sides = conf or table(), len(seq), [r["side"] for r in seq]
    latest = sides[-1]
    out = {"phase": phase, "dimension": dim, "n": n, "latest_side": latest}
    if (phase, dim, latest) not in conf:
        return {**out, "side": latest, "k": sides.count(latest), "conf": None, "p_hat": None, "tier": "medium",
                "basis": "no population confidence for the latest side"}
    p, _, side = max((p_hat(conf[(phase, dim, s)], sides.count(s), n), n - sides[::-1].index(s), s)
                     for s in set(sides) if (phase, dim, s) in conf)
    return {**out, "side": side, "k": sides.count(side), "conf": round(conf[(phase, dim, side)], 4),
            "p_hat": round(p, 4), "tier": tier(p), "basis": "p_hat"}


def render(cells: dict[tuple[str, str], list[dict]], out: Path) -> dict:
    dims, sides = _codebook()
    (out / "memory").mkdir(parents=True, exist_ok=True)
    (out / "not_installed").mkdir(exist_ok=True)
    index: dict[str, list[str]] = defaultdict(list)
    counts, scored = Counter(), []
    for (ph, dim), recs in sorted(cells.items(),
                                  key=lambda kv: (PHASES.index(kv[0][0]), dims.index(kv[0][1]))):
        fname = f"{_slug(ph)}--{_slug(dim)}.md"
        meta = {"dimension": dim, "phase": ph}
        objs = "; ".join(sorted({r["object"] for r in recs}))
        if dim == "Specific rule":  # as in `ours`: one note per phase, applied with its basis stated
            groups: OrderedDict[str, list[dict]] = OrderedDict()
            for r in recs:
                groups.setdefault(r["evidence"], []).append(r)
            fact = f"Project-specific rules this developer stated during {ph}:\n" + "\n".join(
                f"- {g[-1].get('rule') or chr(34) + e + chr(34)}"
                + (f" (condition: \"{g[-1]['condition']}\")" if g[-1]["condition"] else "")
                + (f" (said {len(g)}×)" if len(g) > 1 else "") for e, g in groups.items())
            why = "History:\n" + "\n".join(_rec_line(r, side=False) for r in recs)
            meta.update(side="as stated", object=objs, confidence="medium",
                        history=f"{_plural(len(recs), 'record')}, {_plural(len(groups), 'distinct rule')}")
            how, tag, word = NEUTRAL + " Apply each rule only where it fits what you are doing.", "medium", \
                _plural(len(groups), "rule")
        else:
            seq = sequence(recs)
            if not seq:
                continue
            s = score(ph, dim, seq)
            scored.append(s)
            counts["no_conf"] += s["conf"] is None
            mine = [r for r in seq if r["side"] == s["side"]]
            last, word = mine[-1], s["side"]
            fact = f"During {ph}: {word}. {sides.get(dim, {}).get(word, '')}".strip()
            if last.get("rule"):
                fact += f"\n\nIn this developer's words, as a rule: {last['rule']}"
            stated = f"{_plural(len(mine), 'time')}, most recently on {last['time'][:10]}"
            meta.update(side=word, object=objs)
            if s["tier"] == "low":
                tag, how = None, LOW
                meta.update(confidence="low", n=s["n"], k=s["k"], conf=s["conf"], p_hat=s["p_hat"],
                            installed="no (low confidence: recorded, not loaded at use time)")
                why = "History:\n" + "\n".join(_rec_line(r) for r in seq)
            else:
                tag, how = s["tier"], STABLE if s["tier"] == "high" else NEUTRAL
                meta.update(confidence=tag, stated=stated)
                why = (f"The developer stated this {stated}: \"{last['evidence']}\""
                       + (f" (condition: \"{last['condition']}\")" if last["condition"] else ""))
        counts[tag or "low"] += 1
        trig = f"{PHASE_WHEN[ph]}, {dim_trigger(dim, recs)}"
        m = "\n".join(f"  {k}: {v}" for k, v in meta.items())
        (out / ("memory" if tag else "not_installed") / fname).write_text(
            f"---\nname: {fname[:-3]}\ndescription: {trig} ({word})\nmetadata:\n  type: feedback\n{m}\n---\n\n"
            f"{fact}\n\n**Why:** {why}\n\n**How to apply:** {how}\n")
        if tag:
            index[ph].append(f"- [{dim}]({fname}) — {dim_trigger(dim, recs)} · {tag}: {word}")
    head = ("# Memory\n\nPreferences of this developer: headings are the phases, one note per dimension within a "
            "phase. Open a note when its trigger matches what you are about to do.\n"
            "high = apply directly · medium = apply, and say in one sentence that they asked for it before.\n")
    body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(index[ph]) + "\n" for ph in PHASES if index[ph])
    (out / "memory" / "MEMORY.md").write_text(head + (body or "\n(no preferences recorded yet)\n"))
    return {"n_notes": sum(len(v) for v in index.values()), "n_high": counts["high"], "n_medium": counts["medium"],
            "n_low_not_installed": counts["low"], "n_no_conf": counts["no_conf"],
            "n_records": sum(len(r) for r in cells.values()), "confidence_alpha": ALPHA,
            "confidence_table": table_hash(), "confidence_cells": scored}
