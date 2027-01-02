"""ours_conf_inject: `ours_conf` memory plus an enforced delivery of the note(s) that match the eval point's labels.

Why: in `ours` / `ours_conf` the agent has to notice a trigger line in MEMORY.md and open the right note itself; the
recall judge found the whole preference delivered in 9/44 (`ours`) and 1/38 (`ours_conf`) reliable trials. This
condition takes retrieval out of the agent's hands: before the replay turn, the note(s) for the point's (phase,
dimension) cell are put into the agent's context by a UserPromptSubmit hook (`additionalContext`, the route
tellonce_select uses), verbatim, with the note's own confidence tier ("apply directly" / "apply and say you did").

Oracle: WHICH note is injected is chosen from the point's gold labels (phase, dimension) -- an upper bound on what a
retriever could achieve, not a deployable method. WHAT is injected is only what `ours_conf` built from the user's
history before the cutoff; the gold side / evidence are never read (side agreement is recorded in meta for diagnosis).
Selection, in order: the exact (phase, dimension) note; else a note of the same dimension in another phase
(history_level `same_dimension*` points); else nothing (recorded: the memory does not hold the preference at all).
Low-confidence cells are not installed in `ours_conf`, so they are not injected either (recorded as `low`).
The `ours_conf` memory directory (MEMORY.md + notes) stays installed unless INCLUDE_MEMORY_DIR is False, so the only
difference to `ours_conf` is the forced delivery.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

from tre import config
from collections import Counter, defaultdict

from tre.builders import ours_label
from tre.builders.confidence_format import score, sequence, table_hash
from tre.builders.memory_format import NEUTRAL, PHASE_WHEN, STABLE, _codebook, _slug, keep
from tre.builders.ours_conf import OursConf
from tre.data.models import History, ReplayPoint

INCLUDE_MEMORY_DIR = True
TRIALS = config.CACHE / "trial" / "ours_conf_inject"
HEADER = ("Memory notes for this request. They were written from what this developer asked for in earlier "
          "requests, and match the kind of decision this request involves. Each note says how firmly to apply it "
          "under \"How to apply\"; follow that.")
HOOK = """import json, sys
sys.stdin.read()
d = json.load(open("/opt/condition/inject_context.json"))
if d.get("text"):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": d["text"]}}))
"""


class OursConfInject(OursConf):
    """Same memory as `ours_conf` (same labels, same notes); a separate cache entry so the two never mix."""

    method = "ours_conf_inject"
    version = "3"  # 2: cells.json (every earlier statement per cell) for the structured injected note; 3: `all_records`

    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256(f"inject-v3|{super().key(point, history)}".encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        meta = super().build(point, history, out)
        msgs = ours_label.messages(history.turns)
        cache, _ = ours_label.label(point.user_id, msgs)  # cached by the parent's call: no model call
        cells: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for m in msgs:
            for st in (cache.get(m.turn_id) or {}).get("statements") or []:
                if keep(st["phase"], st["dimension"], st["side"]):
                    cells[(st["phase"], st["dimension"])].append(dict(
                        time=m.timestamp, turn_number=int(m.turn_id.rsplit("#", 1)[1]),
                        trigger=st.get("trigger") or "unprompted", side=st["side"], object=st["object"],
                        evidence=" ".join(st["evidence"].split()), id=m.turn_id,
                        condition=" ".join((st.get("condition") or "").split()),
                        rule=" ".join((st.get("rule") or "").split())))
        out_cells = {}
        for (ph, dim), recs in cells.items():
            fname = f"{_slug(ph)}--{_slug(dim)}.md"
            if dim == "Specific rule":
                out_cells[fname] = {"phase": ph, "dimension": dim, "specific": True, "records": recs}
            else:
                seq = sequence(recs)
                if seq:
                    out_cells[fname] = {"phase": ph, "dimension": dim, "specific": False, "records": seq, "all_records": recs,
                                        "score": score(ph, dim, seq)}
        (out / "cells.json").write_text(json.dumps(out_cells, ensure_ascii=False))
        return meta


MAX_EVIDENCE = 10


def _quote(r: dict, side: bool) -> str:
    t = f"- {r['time'][:10]}, {r['trigger']}" + (f", {r['side']}" if side else "") + f": \"{r['evidence']}\""
    return t + (f" (condition: \"{r['condition']}\")" if r.get("condition") else "")


def render_note(cell: dict) -> str:
    """The injected note, in the memory-note layout: Phase, Dimension, Object, Preference side (with confidence),
    Why, How to apply, Evidence (the developer's earlier messages in this cell)."""
    _, sides = _codebook()
    ph, dim, recs = cell["phase"], cell["dimension"], cell["records"]
    objs = [o for o, _ in Counter(r["object"] for r in recs).most_common()]
    if cell["specific"]:
        groups: dict[str, list[dict]] = {}
        for r in recs:
            groups.setdefault(r["evidence"], []).append(r)
        side = "project-specific rules, as stated:\n" + "\n".join(
            f"  - {g[-1].get('rule') or chr(34) + e + chr(34)}"
            + (f" (condition: \"{g[-1]['condition']}\")" if g[-1]["condition"] else "") for e, g in groups.items())
        why = f"The developer stated {len(recs)} project rule(s) while {ph.replace('general preference', 'working')}."
        how, tier, ev = NEUTRAL + " Apply each rule only where it fits what you are doing.", "medium", recs
    else:
        sc = cell["score"]
        mine = [r for r in recs if r["side"] == sc["side"]]
        last, n = mine[-1], len(recs)
        defn = sides.get(dim, {}).get(sc["side"], "")
        others = Counter(r["side"] for r in recs if r["side"] != sc["side"])
        side = f"{sc['side']}" + (f". {defn}" if defn else "")
        if last.get("rule"):
            side += f"\n  In the developer's words, as a rule: {last['rule']}"
        if others:
            side += "\n  Also stated in this cell: " + "; ".join(f"{k} ({v}x)" for k, v in others.most_common())
        tier = sc["tier"]
        why = (f"Of the developer's {n} earlier statement(s) in this cell, {len(mine)} take this side, most recently "
               f"on {last['time'][:10]}. Confidence: {tier}.")
        how, ev = STABLE if tier == "high" else NEUTRAL, recs
    shown = ev[-MAX_EVIDENCE:]
    evidence = "\n".join(_quote(r, side=not cell["specific"]) for r in shown)
    if len(ev) > len(shown):
        evidence = f"(latest {len(shown)} of {len(ev)})\n" + evidence
    return (f"Phase: {ph} ({PHASE_WHEN[ph].lower()})\nDimension: {dim}\nObject: {'; '.join(objs)}\n"
            f"User preference side ({tier} confidence): {side}\nWhy: {why}\nHow to apply: {how}\n"
            f"Evidence (the developer's earlier messages in this cell, oldest first):\n{evidence}")


def _strip_frontmatter(md: str) -> str:
    return re.sub(r"\A---\n.*?\n---\n+", "", md, count=1, flags=re.S).strip()


def _meta_of(md: str) -> dict[str, str]:
    m = re.match(r"---\n(.*?)\n---", md, re.S)
    return {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in (m.group(1) if m else "").splitlines())}


def select(point: ReplayPoint, memory: Path, installed: set[str], not_installed: set[str]) -> list[dict]:
    """One entry per gold label: {label, status, note, side_ok}. status: exact | dimension | low | absent."""
    out, used = [], set()
    for lab in point.labels.items:
        want = f"{_slug(lab.phase)}--{_slug(lab.dimension)}.md"
        if want in installed:
            note, status = want, "exact"
        else:
            same_dim = sorted(f for f in installed if f.endswith(f"--{_slug(lab.dimension)}.md"))
            note, status = (same_dim[0], "dimension") if same_dim else (None, "absent")
            if note is None and (want in not_installed or any(f.endswith(f"--{_slug(lab.dimension)}.md")
                                                              for f in not_installed)):
                status = "low"
        side_ok = tier = None
        if note:
            nm = _meta_of((memory / note).read_text())
            side_ok, tier = nm.get("side") == lab.side, nm.get("confidence")
        out.append({"label": [lab.phase, lab.object, lab.dimension, lab.side], "status": status, "note": note,
                    "tier": tier, "side_ok": side_ok, "duplicate": bool(note and note in used)})
        if note:
            used.add(note)
    return out


def prepare_trial(point: ReplayPoint, history: History, cond: Path) -> Path:
    """Per-trial condition dir: the ours_conf memory + the forced-delivery hook and the selected notes' text."""
    labs = json.dumps([[x.phase, x.dimension] for x in point.labels.items])
    key = hashlib.sha256(f"fmt2|{cond.name}|{table_hash()}|{labs}|{INCLUDE_MEMORY_DIR}|{HEADER}".encode()).hexdigest()[:16]
    d = TRIALS / key
    if (d / "meta.json").exists():
        return d
    tmp = d.with_name(d.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "files").mkdir(parents=True)
    installed = {p.name for p in (cond / "memory").glob("*.md") if p.name != "MEMORY.md"}
    not_installed = {p.name for p in (cond / "not_installed").glob("*.md")}
    sel = select(point, cond / "memory", installed, not_installed)
    notes = list(dict.fromkeys(s["note"] for s in sel if s["note"]))
    cells = json.loads((cond / "cells.json").read_text())
    body = "\n\n".join(f"### Memory note {i}\n{render_note(cells[n])}" for i, n in enumerate(notes, 1))
    inject = f"{HEADER}\n\n{body}" if notes else ""
    (tmp / "files" / "inject_context.json").write_text(json.dumps({"text": inject}, ensure_ascii=False))
    (tmp / "files" / "ups_inject.py").write_text(HOOK)
    (tmp / "settings.json").write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
        {"type": "command", "command": "python3 /opt/condition/ups_inject.py"}]}]}}))
    if INCLUDE_MEMORY_DIR:
        shutil.copytree(cond / "memory", tmp / "memory")
    build = json.loads((cond / "meta.json").read_text())
    tiers = [s["tier"] for s in sel]
    meta = {**{k: build[k] for k in ("method", "version", "point_id", "statement_id", "cutoff", "history_key",
                                     "n_notes", "aux_model", "aux_cost_usd") if k in build},
            "build_dir": str(cond), "selection": sel, "n_injected_notes": len(notes), "injected_notes": notes,
            "injected_chars": len(inject), "injected_tiers": tiers, "include_memory_dir": INCLUDE_MEMORY_DIR,
            "oracle": "note chosen from the point's gold (phase, dimension); text from pre-cutoff history only"}
    (tmp / "inspect.md").write_text(f"Selection: {json.dumps(sel, indent=1)}\n\nInjected ({len(inject)} chars):\n\n"
                                    + (inject or "(nothing injected)") + "\n")
    (tmp / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    shutil.rmtree(d, ignore_errors=True)
    tmp.rename(d)
    return d
