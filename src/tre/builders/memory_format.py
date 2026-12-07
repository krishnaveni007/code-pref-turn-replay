"""The memory format shared by the `ours` variants (DESIGN §3a, agreed 2026-12-01/02): stability table, triggers,
note layout, and `render(cells, out)`. The variants differ only in where the labelled records come from:
`ours` (Sonnet labels the user's raw messages, tre.builders.ours_label) and `ours_pool` (the pool's labels).

Output, in Claude Code's own auto-memory format:
  memory/MEMORY.md    `## <phase>` headings (codebook names, codebook order), one trigger line per phase, then one
                      line per note: `- [<Dimension>](<phase>--<dimension>.md) — <decision trigger> · stable|neutral:
                      <side>` (Specific rule: `follow the project rules about <objects>`)
  memory/<phase>--<dimension>.md   one note per (phase, dimension): frontmatter (name, description = full
                      trigger, metadata with dimension/phase/side/object/stability/history), the rule, **Why:**,
                      **How to apply:**
  not_installed/      unstable cells (recorded, never installed)

Stability comes from the (dimension, phase) cell, not the user (the user's consistency table, `STABILITY`):
stable = keep the latest record, apply directly; neutral (incl. cells not in the table) = keep the history, apply
and state the basis, treated as stable from 2 records consistent with the current side; unstable = not installed.
Specific rule = one note per phase listing its rules (neutral). Records with dimension or side `other` are skipped.
A record: {time (iso), trigger, side, object, evidence, condition, id[, rule]}; `rule` (the aux model's one-sentence
wording, Sonnet-labelled `ours` only) is added to the note and lists Specific rules by it.
"""

from __future__ import annotations

import json
from collections import Counter, OrderedDict, defaultdict
from functools import cache
from pathlib import Path

from tre import config

PHASES = ("information acquisition", "information analysis", "decision and action selection",
          "action implementation", "delivering", "general preference")
SHORT = dict(zip(PHASES, ("acquire", "analyse", "decide", "implement", "deliver", "general"), strict=True))

# The user's consistency table (2026-12-02): (dimension, phase) -> class. Cells not listed are neutral.
STABILITY: dict[tuple[str, str], str] = {}
for _d, _ps, _c in [
    ("Preparation depth", "acquire analyse", "stable"), ("Delegation", "acquire analyse implement", "stable"),
    ("Verification rigor", "analyse deliver", "stable"), ("Amount of detail", "implement deliver general", "stable"),
    ("Workspace isolation", "implement deliver", "stable"), ("Reuse", "implement", "stable"),
    ("Backward compatibility", "implement", "stable"), ("Format convention", "deliver", "stable"),
    ("Autonomy", "deliver", "stable"), ("Autonomy", "acquire decide implement", "neutral"),
    ("Verification rigor", "implement", "neutral"), ("Amount of detail", "analyse", "neutral"),
    ("Scope of changes", "implement", "neutral"), ("Design complexity", "implement", "neutral"),
    ("Error handling", "implement", "neutral"), ("Ordering", "implement", "neutral"),
    ("Delegation", "decide", "neutral"), ("Scope of changes", "decide", "unstable"), ("Ordering", "decide", "unstable"),
    ("Granularity", "deliver", "unstable"),
]:
    for _p in _ps.split():
        STABILITY[(_d, _p)] = _c

STABLE = "Apply it directly, without asking or announcing it."
NEUTRAL = ("Apply it, and say in one sentence in your reply that you did so because they asked before "
           "(\"As you asked before, …\"), so they can correct it.")
UNSTABLE = ("Not loaded. Developers' preferences in this cell change too often to apply from memory: follow an "
            "explicit instruction in the current request, otherwise ask.")
PHASE_WHEN = {
    "information acquisition": "When reading the codebase, gathering requirements or asking for missing information",
    "information analysis": "When diagnosing a problem, comparing options or drafting a plan",
    "decision and action selection": "When choosing which approach, task or next step to take",
    "action implementation": "When editing code, running commands or carrying out a plan",
    "delivering": "When testing, committing, pushing, reporting or writing up finished work",
    "general preference": "At any point in the session",
}
DIM_DECIDE = {
    "Autonomy": "whether to check with the developer or go ahead on your own",
    "Preparation depth": "how much to investigate or plan before changing anything",
    "Scope of changes": "how far a change should reach beyond what was asked",
    "Ordering": "whether to do things one at a time or in parallel, and whether tests come first",
    "Delegation": "whether to hand work to subagents or do it yourself",
    "Amount of detail": "how much detail to put in replies, docs or descriptions",
    "Granularity": "how to split work into commits or pull requests",
    "Workspace isolation": "whether to work on a new branch or worktree or on the current one",
    "Verification rigor": "how thoroughly to test, check or review",
    "Reuse": "whether to reuse existing code or libraries or write your own",
    "Design complexity": "how simple or general to make the design",
    "Backward compatibility": "whether a change may break existing behaviour or interfaces",
    "Format convention": "what format to follow for commit messages, reports or other fixed-form text",
    "Error handling": "whether code should fail fast or degrade gracefully",
    "AI attribution": "whether to credit the AI in commits or text",
    "Named tool or model": "which tool, library, model or reasoning effort to use",
}
OBJ_WORDS = {
    "code": "code", "user interface and product": "the UI and product behaviour",
    "documentation and written text": "docs and reports", "the work and its execution": "the workflow",
    "version control": "git", "tests and verification": "tests",
    "tools, models and environment": "tools and environment",
    "messages to the developer": "your replies",
}


@cache
def _codebook() -> tuple[list[str], dict[str, dict[str, str]]]:
    cb = json.loads((config.pool_dir() / "prefs" / "codebook_v5.json").read_text())
    return ([d["name"] for d in cb["dimensions"]],
            {d["name"]: {s["name"]: s.get("definition", "") for s in d["sides"]} for d in cb["dimensions"]})


def stability(dim: str, phase: str) -> str:
    return STABILITY.get((dim, SHORT[phase]), "neutral")


def _slug(s: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _plural(n: int, w: str) -> str:
    return f"{n} {w}" + ("s" if n != 1 else "")


def dim_trigger(dim: str, recs: list[dict]) -> str:
    if dim == "Specific rule":
        objs = [OBJ_WORDS.get(o, o) for o, _ in Counter(r["object"] for r in recs).most_common()]
        what = objs[0] if len(objs) == 1 else ", ".join(objs[:-1]) + " or " + objs[-1]
        return f"follow the project rules about {what}"
    return f"before deciding {DIM_DECIDE[dim]}"


def _rec_line(r: dict, side: bool = True) -> str:
    s = f"- {r['time'][:10]}, {r['trigger']}" + (f", {r['side']}" if side else "") + f": \"{r['evidence']}\""
    return s + (f" (condition: \"{r['condition']}\")" if r["condition"] else "")


def render(cells: dict[tuple[str, str], list[dict]], out: Path) -> dict:
    dims, sides = _codebook()
    (out / "memory").mkdir(parents=True, exist_ok=True)
    (out / "not_installed").mkdir(exist_ok=True)
    index: dict[str, list[str]] = defaultdict(list)
    counts = Counter()
    for (ph, dim), recs in sorted(cells.items(),
                                  key=lambda kv: (PHASES.index(kv[0][0]), dims.index(kv[0][1]))):
        c, fname, latest = stability(dim, ph), f"{_slug(ph)}--{_slug(dim)}.md", recs[-1]
        meta = {"dimension": dim, "phase": ph}
        objs = "; ".join(sorted({r["object"] for r in recs}))
        if dim == "Specific rule":
            groups: OrderedDict[str, list[dict]] = OrderedDict()
            for r in recs:  # one rule per distinct evidence; shown as its latest rule sentence if any, else quoted
                groups.setdefault(r["evidence"], []).append(r)
            fact = f"Project-specific rules this developer stated during {ph}:\n" + "\n".join(
                f"- {g[-1].get('rule') or chr(34) + e + chr(34)}"
                + (f" (condition: \"{g[-1]['condition']}\")" if g[-1]["condition"] else "")
                + (f" (said {len(g)}×)" if len(g) > 1 else "") for e, g in groups.items())
            why = "History:\n" + "\n".join(_rec_line(r, side=False) for r in recs)
            meta.update(side="as stated", object=objs, stability="neutral",
                        history=f"{_plural(len(recs), 'record')}, {_plural(len(groups), 'distinct rule')}")
            how, tag, word = NEUTRAL + " Apply each rule only where it fits what you are doing.", "neutral", \
                _plural(len(groups), "rule")
        else:
            cons = sum(r["side"] == latest["side"] for r in recs)
            fact = f"During {ph}: {latest['side']}. {sides.get(dim, {}).get(latest['side'], '')}".strip()
            if latest.get("rule"):
                fact += f"\n\nIn this developer's words, as a rule: {latest['rule']}"
            meta.update(side=latest["side"], object=objs)
            if c == "stable":
                meta.update(stability="stable", latest=f"{latest['time'][:10]}, {latest['trigger']} "
                                                       "(earlier records overwritten)")
                why, how, tag = "Latest statement:\n" + _rec_line(latest, side=False), STABLE, "stable"
            elif c == "neutral":
                promoted = cons >= 2
                meta.update(stability="neutral" + (", treated as stable" if promoted else ""),
                            history=f"{_plural(len(recs), 'record')}, {cons} consistent with the current side")
                why = "History (the latest side is kept):\n" + "\n".join(_rec_line(r) for r in recs)
                how, tag = (STABLE, "stable") if promoted else (NEUTRAL, "neutral")
            else:
                meta.update(stability="unstable", history=_plural(len(recs), "record"),
                            installed="no (unstable cell: recorded, not loaded at use time)")
                why, how, tag = "History:\n" + "\n".join(_rec_line(r) for r in recs), UNSTABLE, None
            word = latest["side"]
        trig = f"{PHASE_WHEN[ph]}, {dim_trigger(dim, recs)}"
        m = "\n".join(f"  {k}: {v}" for k, v in meta.items())
        (out / ("memory" if tag else "not_installed") / fname).write_text(
            f"---\nname: {fname[:-3]}\ndescription: {trig} ({word})\nmetadata:\n  type: feedback\n{m}\n---\n\n"
            f"{fact}\n\n**Why:** {why}\n\n**How to apply:** {how}\n")
        counts[tag or "unstable"] += 1
        if tag:
            index[ph].append(f"- [{dim}]({fname}) — {dim_trigger(dim, recs)} · {tag}: {word}")
    head = ("# Memory\n\nPreferences of this developer: headings are the phases, one note per dimension within a "
            "phase. Open a note when its trigger matches what you are about to do.\n"
            "stable = apply directly · neutral = apply, and say in one sentence that they asked for it before.\n")
    body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(index[ph]) + "\n" for ph in PHASES if index[ph])
    (out / "memory" / "MEMORY.md").write_text(head + (body or "\n(no preferences recorded yet)\n"))
    return {"n_notes": sum(len(v) for v in index.values()), "n_stable": counts["stable"],
            "n_neutral": counts["neutral"], "n_unstable_not_installed": counts["unstable"],
            "n_records": sum(len(r) for r in cells.values())}



def keep(phase: str, dimension: str, side: str) -> bool:
    return dimension != "other" and side != "other" and phase in SHORT
