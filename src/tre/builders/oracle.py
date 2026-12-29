"""Oracle ablations (precision = recall = 1): the memory holds ONLY the preference the turn needed.
These read the held-out turn's own preference on purpose; they are upper bounds, never a method.

oracle_prose      MEMORY.md = one note: the rubric's `memory_needed` (the knowledge that would have avoided the pushback;
                  for unprompted points the removed prose itself), as plain language.
oracle_codebook   MEMORY.md = the point's own codebook label(s), rendered exactly like an `ours_conf_inline` line
                  ([high] tier, the side's definition, the developer's own words), with the same header.
oracle_note       MEMORY.md = our full topic-note format (name/description/metadata frontmatter, the fact, "In this
                  developer's words, as a rule", **Why:**, **How to apply:**) written INTO MEMORY.md for the point's own
                  label(s): no topic file, no pointer. The rule sentence is the rubric's `memory_needed` (it plays the
                  role the model-written rule sentence plays in `ours_conf`); every note of the turn carries it.
oracle_relabel    the point's own correction relabelled by the PIPELINE labeler (ours_extract_v1; reports/eval/relabel_eval_points.json,
                  scripts/relabel_eval_points.py) and rendered by the real `ours_conf_inline` renderer: phase, side, the
                  developer's rule sentence, its condition and quote, tier [high]. Empty if the labeler returned nothing.
oracle_relabel_note  the same relabelled statements, but written as our full topic notes (frontmatter, fact, "In this
                  developer's words, as a rule", **Why:**, **How to apply:**) INSIDE MEMORY.md, one note per (phase,
                  dimension) cell, the way `ours_conf` writes them to topic files. No file, no pointer.
oracle_retrieval  perfect RETRIEVAL over the REAL learned memory: the user's history cells exactly as `ours_conf_inline` builds
                  them (pipeline labels, rule sentences from earlier statements, real tiers/counts/dates; nothing from the
                  pushback text), keeping only the cells whose dimension equals the pushback's (from the relabelled pushback,
                  reports/eval/relabel_eval_points.json), in ANY phase and with whatever side history learned, so wrong-phase
                  and wrong-side learning shows through. Low-confidence cells stay out (as in the real method). A "Specific
                  rule" pushback keeps the specific-rule cell(s) of its phase. No matching cell -> empty memory.
All write a single memory/MEMORY.md, so delivery is identical to `ours_conf_inline`."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tre.builders.memory_format import DIM_DECIDE, PHASE_WHEN, PHASES, _codebook
from tre.builders.confidence_format import STABLE
from tre.builders.memory_wrap import HEADER_INLINE, _first_sentence
from tre.data.models import History, ReplayPoint
from tre.judge import rubric as rb


def _needed(point: ReplayPoint) -> str:
    p = rb.rubric_path(point.point_id)
    if not p.exists():
        raise FileNotFoundError(f"no rubric for {point.point_id}; build it first (replay judge builds it)")
    return json.loads(p.read_text())["memory_needed"].strip()


class _Oracle:
    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256(f"{self.method}|{self.version}|{point.point_id}".encode()).hexdigest()

    def _write(self, out: Path, body: str) -> dict:
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)
        return {"memory_chars": len(body), "n_notes": 1}


class OracleProse(_Oracle):
    method = "oracle_prose"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        body = ("# Memory\n\nA preference of this developer, from their earlier requests. Apply it directly, without "
                "asking or announcing it.\n\n- " + _needed(point) + "\n")
        return self._write(out, body)


class OracleCodebook(_Oracle):
    method = "oracle_codebook"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        _, sides = _codebook()
        by_phase: dict[str, list[str]] = {ph: [] for ph in PHASES}
        for lab in point.labels.items:
            what = _first_sentence(sides.get(lab.dimension, {}).get(lab.side, ""))
            by_phase[lab.phase].append(
                f"- **{lab.dimension}** ({lab.object}) — {DIM_DECIDE.get(lab.dimension, lab.dimension).capitalize()}: "
                f"**{lab.side}** [high]. {what.rstrip('. ') + '. ' if what else ''}Said 1× (last {point.time.date()}): "
                f"\"{lab.evidence}\"")
        body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(v) + "\n" for ph, v in by_phase.items() if v)
        return self._write(out, HEADER_INLINE + body)


def _slug(t: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in t.lower()).split())


class OracleNote(_Oracle):
    method = "oracle_note"
    version = "2"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        _, sides = _codebook()
        rule = _needed(point)
        notes = []
        for i, lab in enumerate(point.labels.items):
            name = f"{_slug(lab.phase)}--{_slug(lab.dimension)}"
            fact = f"During {lab.phase}: {lab.side}. {sides.get(lab.dimension, {}).get(lab.side, '')}".strip()
            fact += f"\n\nIn this developer's words, as a rule: {rule}"
            stated = f"1 time, most recently on {point.time.date()}"
            why = f"The developer stated this {stated}: \"{lab.evidence}\""
            trig = f"{PHASE_WHEN[lab.phase]}, before deciding {DIM_DECIDE.get(lab.dimension, lab.dimension)}"
            notes.append(
                f"---\nname: {name}\ndescription: {trig} ({lab.side})\nmetadata:\n  type: feedback\n"
                f"  dimension: {lab.dimension}\n  phase: {lab.phase}\n  side: {lab.side}\n  object: {lab.object}\n"
                f"  confidence: high\n  stated: {stated}\n---\n\n{fact}\n\n**Why:** {why}\n\n**How to apply:** {STABLE}\n")
        body = ("# Memory\n\nPreferences of this developer, written out in full below (one note per dimension). "
                "Each note says when it applies, why, and how to apply it.\n\n" + "\n".join(notes))
        return self._write(out, body)


class OracleRelabel(_Oracle):
    method = "oracle_relabel"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        import tempfile

        from tre.builders.memory_wrap import OursConfInline
        f = rb.config.REPO / "reports/eval/relabel_eval_points.json"
        row = next((v for v in json.loads(f.read_text()).values() if v.get("point_id") == point.point_id), None)
        if row is None:
            raise FileNotFoundError(f"{point.point_id} not in {f}")
        cells: dict[str, dict] = {}
        seen = set()
        for st in row["pipeline"]:
            if (st["dimension"], st["evidence"]) in seen:
                continue
            seen.add((st["dimension"], st["evidence"]))
            c = cells.setdefault(f"{st['phase']}--{st['dimension']}", {
                "phase": st["phase"], "dimension": st["dimension"], "specific": st["dimension"] == "Specific rule",
                "records": [], "score": {"tier": "high", "side": st["side"]}})
            c["records"].append({"time": point.time.isoformat(), "turn_number": point.statement_turn, "trigger": st["trigger"],
                                 "side": st["side"], "object": st["object"], "evidence": st["evidence"],
                                 "condition": st["condition"], "rule": st["rule"], "id": row["turn_id"]})
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cells.json").write_text(json.dumps(cells))
            body, extra = OursConfInline().render(Path(td))
        return {**self._write(out, body), "n_notes": extra.get("n_notes", 0)}


class OracleRelabelNote(_Oracle):
    method = "oracle_relabel_note"
    version = "1"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        from tre.builders.memory_format import NEUTRAL, _slug, dim_trigger
        f = rb.config.REPO / "reports/eval/relabel_eval_points.json"
        row = next((v for v in json.loads(f.read_text()).values() if v.get("point_id") == point.point_id), None)
        if row is None:
            raise FileNotFoundError(f"{point.point_id} not in {f}")
        _, sides = _codebook()
        date = str(point.time.date())
        cells: dict[tuple[str, str], list[dict]] = {}
        seen = set()
        for st in row["pipeline"]:
            if (st["dimension"], st["evidence"]) not in seen:
                seen.add((st["dimension"], st["evidence"]))
                cells.setdefault((st["phase"], st["dimension"]), []).append(st)
        notes = []
        for (ph, dim), recs in sorted(cells.items(), key=lambda kv: (PHASES.index(kv[0][0]), kv[0][1])):
            cond = lambda r: f' (condition: "{r["condition"]}")' if r["condition"] else ""  # noqa: E731
            objs = "; ".join(dict.fromkeys(r["object"] for r in recs))
            if dim == "Specific rule":
                fact = f"Project-specific rules this developer stated during {ph}:\n" + "\n".join(
                    f"- {r.get('rule') or chr(34) + r['evidence'] + chr(34)}{cond(r)}" for r in recs)
                why = "History:\n" + "\n".join(f"- {date}, correction: \"{r['evidence']}\"{cond(r)}" for r in recs)
                how, side, conf = NEUTRAL + " Apply each rule only where it fits what you are doing.", "as stated", "medium"
                stated = f"{len(recs)} rule(s)"
            else:
                last = recs[-1]
                side = last["side"]
                fact = f"During {ph}: {side}. {sides.get(dim, {}).get(side, '')}".strip()
                if last.get("rule"):
                    fact += f"\n\nIn this developer's words, as a rule: {last['rule']}"
                stated = f"1 time, most recently on {date}"
                why = f"The developer stated this {stated}: \"{last['evidence']}\"{cond(last)}"
                how, conf = STABLE, "high"
            trig = f"{PHASE_WHEN[ph]}, {dim_trigger(dim, recs)}"
            notes.append(
                f"---\nname: {_slug(ph)}--{_slug(dim)}\ndescription: {trig} ({side})\nmetadata:\n  type: feedback\n"
                f"  dimension: {dim}\n  phase: {ph}\n  side: {side}\n  object: {objs}\n  confidence: {conf}\n"
                f"  stated: {stated}\n---\n\n{fact}\n\n**Why:** {why}\n\n**How to apply:** {how}\n")
        body = ("# Memory\n\nPreferences of this developer, written out in full below (one note per dimension). "
                "Each note says when it applies, why, and how to apply it.\n\n"
                + ("\n".join(notes) if notes else "(no preferences recorded yet)\n"))
        return {**self._write(out, body), "n_notes": len(notes)}


class OracleRetrieval:
    method = "oracle_retrieval"
    version = "1"

    def transform(self, cells: dict) -> dict:
        return cells

    def select(self, cells: dict, row: dict) -> dict:
        dims = {st["dimension"] for st in row["pipeline"] if st["dimension"] != "Specific rule"}
        spec_phases = {st["phase"] for st in row["pipeline"] if st["dimension"] == "Specific rule"}
        return {k: c for k, c in cells.items()
                if (not c["specific"] and c["dimension"] in dims) or (c["specific"] and c["phase"] in spec_phases)}

    def key(self, point: ReplayPoint, history: History) -> str:
        from tre.builders.ours_conf_inject import OursConfInject
        return hashlib.sha256(f"{self.method}|{self.version}|{OursConfInject().key(point, history)}".encode()).hexdigest()

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        import tempfile

        from tre.builders.base import build_cached
        from tre.builders.memory_wrap import CARRY, OursConfInline
        from tre.builders.ours_conf_inject import OursConfInject
        f = rb.config.REPO / "reports/eval/relabel_eval_points.json"
        row = next((v for v in json.loads(f.read_text()).values() if v.get("point_id") == point.point_id), None)
        if row is None:
            raise FileNotFoundError(f"{point.point_id} not in {f}")
        src, meta = build_cached(OursConfInject(), point, history)
        cells = json.loads((src / "cells.json").read_text())
        dims = {st["dimension"] for st in row["pipeline"] if st["dimension"] != "Specific rule"}
        spec_phases = {st["phase"] for st in row["pipeline"] if st["dimension"] == "Specific rule"}
        keep = self.select(cells, row)
        keep = self.transform(keep)
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cells.json").write_text(json.dumps(keep))
            body, extra = OursConfInline().render(Path(td))
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)
        return {**{k: meta[k] for k in CARRY if k in meta}, "source_build": str(src), "memory_chars": len(body),
                "n_notes": extra.get("n_notes", 0), "n_history_cells": len(cells), "n_kept_cells": len(keep)}


GENERALIZE_PROMPT = rb.config.REPO / "prompts" / "rule_generalize_v1.md"
GEN_CACHE = rb.config.CACHE / "rule_generalize"


def generalize_cell(c: dict) -> str:
    """One general rule from ALL of a cell's statements on its winning side (history only; the pushback is never seen).
    Cached by the statements + prompt hash."""
    from tre.aux import call_json, method_model, prompt_hash
    _, sides = _codebook()
    side = c["score"]["side"]
    mine = [r for r in c["records"] if r["side"] == side]
    st = "\n".join(f"- {r['time'][:10]}: \"{r['evidence']}\"; rule for that statement: {r.get('rule') or '(none)'}"
                    + (f"; condition: \"{r['condition']}\"" if r.get("condition") else "") for r in mine)
    prompt = (GENERALIZE_PROMPT.read_text().replace("{{DIMENSION}}", c["dimension"]).replace("{{SIDE}}", side)
              .replace("{{SIDE_DEFINITION}}", sides.get(c["dimension"], {}).get(side, "")).replace("{{PHASE}}", c["phase"])
              .replace("{{STATEMENTS}}", st))
    key = hashlib.sha256(f"{method_model()}|{prompt_hash(GENERALIZE_PROMPT)}|{prompt}".encode()).hexdigest()[:20]
    f = GEN_CACHE / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text())["rule"]
    obj, usage = call_json(prompt, model=method_model())
    rule = str(obj.get("rule") or "").strip()
    if not rule:
        raise ValueError("empty generalized rule")
    GEN_CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"rule": rule, "n_statements": len(mine), "cost_usd": usage.cost_usd, "prompt": prompt}, indent=1))
    return rule


class OracleRetrievalGen(OracleRetrieval):
    """oracle_retrieval with each kept (non-specific) cell's rule sentence rewritten into one general rule from all its
    statements on the winning side. Only history is read, so the rewrite is a legitimate method step, not an oracle."""

    method = "oracle_retrieval_gen"
    version = "1"

    def transform(self, cells: dict) -> dict:
        out = {}
        for k, c in cells.items():
            if c["specific"] or c["score"]["tier"] == "low":
                out[k] = c
                continue
            side = c["score"]["side"]
            recs = [dict(r) for r in c["records"]]
            last = max((i for i, r in enumerate(recs) if r["side"] == side), key=lambda i: i)
            recs[last]["rule"] = generalize_cell(c)
            out[k] = {**c, "records": recs}
        return out


class OracleRetrievalExact(OracleRetrieval):
    """Precision 1: keep ONLY the history cell(s) at the pushback's exact (phase, dimension) -- the section of MEMORY.md
    the oracle points at. Whatever side history learned there is shown as learned (wrong side stays wrong). A pushback
    whose (phase, dimension) was never learned (or only at low confidence) gets an empty memory. A "Specific rule"
    pushback keeps the specific-rule cell of its phase."""

    method = "oracle_retrieval_exact"
    version = "1"

    def select(self, cells: dict, row: dict) -> dict:
        want = {(st["phase"], st["dimension"]) for st in row["pipeline"]}
        return {k: c for k, c in cells.items()
                if (c["phase"], "Specific rule" if c["specific"] else c["dimension"]) in want}


class OracleRetrievalExactGen(OracleRetrievalGen):
    """oracle_retrieval_exact selection (only the cell at the pushback's exact phase + dimension) with that cell's rule
    rewritten into one general rule from all its statements on the winning side."""

    method = "oracle_retrieval_exact_gen"
    version = "1"
    select = OracleRetrievalExact.select


class _AblateBase:
    """Ablation on the best-matching HISTORY statement per correction turn (reports/eval/ablation_targets.json, picked by a
    judge from the pre-cutoff history; the pushback text is never in memory). Same placement as inline (one MEMORY.md)."""

    version = "1"

    def key(self, point: ReplayPoint, history: History) -> str:
        from tre.builders.ours_conf_inject import OursConfInject
        return hashlib.sha256(f"{self.method}|{self.version}|{OursConfInject().key(point, history)}".encode()).hexdigest()

    def _target(self, point):
        f = rb.config.REPO / "reports/eval/ablation_targets.json"
        t = json.loads(f.read_text()).get(point.point_id)
        if t is None:
            raise FileNotFoundError(f"{point.point_id} has no ablation target")
        return t

    def _cells(self, point, history):
        from tre.builders.base import build_cached
        from tre.builders.ours_conf_inject import OursConfInject
        src, meta = build_cached(OursConfInject(), point, history)
        return json.loads((src / "cells.json").read_text()), meta, src

    def _emit(self, out, body, meta, src, **extra):
        from tre.builders.memory_wrap import CARRY
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)
        return {**{k: meta[k] for k in CARRY if k in meta}, "source_build": str(src), "memory_chars": len(body), **extra}


class AblateNote(_AblateBase):
    """The single codebook note for the matched statement: one inline line in the real renderer, carrying the matched
    statement's own rule sentence and quote, with its cell's real side, tier and statement count. Nothing else."""

    method = "ablate_note"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        import tempfile

        from tre.builders.memory_wrap import OursConfInline
        t = self._target(point)
        cells, meta, src = self._cells(point, history)
        c = cells[t["cell"]]
        rec = next(r for r in c["records"] if r["id"] == t["rid"] and r["evidence"] == t["evidence"])
        if c["specific"]:
            keep = {t["cell"]: {**c, "records": [rec]}}
        else:
            others = [r for r in c["records"] if r is not rec and r["side"] == rec["side"]]
            sc = dict(c["score"])
            if sc["tier"] == "low" or sc["side"] != rec["side"]:  # not shown by the real method; show it so the arm is defined
                sc = {**sc, "tier": "medium", "side": rec["side"]}
            keep = {t["cell"]: {**c, "score": sc, "records": others + [rec]}}  # matched statement last = the one the line shows
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "cells.json").write_text(json.dumps(keep))
            body, _ = OursConfInline().render(Path(td))
        return self._emit(out, body, meta, src, group=t["group"])


class AblateStatement(_AblateBase):
    """The original historical statement alone: the developer's full message (head+tail clipped), under the same
    section heading, in the same MEMORY.md and header sentence, with no codebook fields (no dimension, side, tier, rule)."""

    method = "ablate_statement"

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        from tre.builders import ours_label
        from tre.builders.memory_format import PHASE_WHEN
        t = self._target(point)
        cells, meta, src = self._cells(point, history)
        m = next(m for m in ours_label.messages(history.turns) if m.turn_id == t["rid"])
        text = m.text.strip()
        if len(text) > 900:
            text = text[:600] + "\n[... middle omitted ...]\n" + text[-250:]
        body = ("# Memory\n\nPreferences of this developer, from their earlier requests, grouped by when they matter. "
                "Each entry is something the developer wrote in an earlier request, in their own words.\n"
                f"\n## {t['phase']}\n{PHASE_WHEN[t['phase']]}:\n- (last {m.timestamp[:10]}) \"{text}\"\n")
        return self._emit(out, body, meta, src, group=t["group"], message_chars=len(m.text))
