"""tellonce_mem / pskills_mem: the SAME learned content as `tellonce_select` / `pskills_skill`, delivered through the
auto-loaded MEMORY.md instead of the method's own route (user request 2026-12-17). Isolates the delivery route from
what was learned.

tellonce_mem   MEMORY.md = every active rule of the frozen TellOnce library (tre.builders.tellonce build for the same
               point, read from the cache), rendered with TellOnce's own `render_rule`, followed by TellOnce's
               memory_instruction. No test-time selection and no UserPromptSubmit hook: the whole library is always loaded.
pskills_mem    MEMORY.md = the body of the pskills `SKILL.md` (frontmatter dropped). No skill is installed, so nothing
               to invoke: the preferences are always loaded.

The underlying builds are reused (`build_cached`), so no learning or aux call is repeated. The point's own labels are
never read. Both write only memory/MEMORY.md (a single file; Claude Code loads the first 200 lines).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from tre.builders.base import build_cached
from tre.builders.confidence_format import TABLE_DIM, score, sequence, table_dim
from tre.builders.memory_format import DIM_DECIDE, PHASE_WHEN, PHASES, _codebook, _slug, dim_trigger
from tre.builders.ours_conf_inject import OursConfInject
from tre.builders.pskills import PSkills
from tre.builders.tellonce import NAMESPACE, TellOnce, _contract, _lib
from tre.data.models import History, ReplayPoint

CARRY = ("aux_model", "aux_input_tokens", "aux_output_tokens", "aux_cost_usd", "aux_cost_this_build_usd", "aux_note")


class _Wrap:
    base = None  # underlying builder class

    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256(f"{self.method}|{self.version}|{self.base().key(point, history)}".encode()).hexdigest()

    def _write(self, out: Path, body: str) -> None:
        (out / "memory").mkdir(parents=True, exist_ok=True)
        (out / "memory" / "MEMORY.md").write_text(body)

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        src, meta = build_cached(self.base(), point, history)
        body, extra = self.render(src)
        self._write(out, body)
        return {**{k: meta[k] for k in CARRY if k in meta}, "source_build": str(src), "memory_chars": len(body),
                "memory_lines": len(body.splitlines()), **extra}


class TellOnceMem(_Wrap):
    method = "tellonce_mem"
    version = "1"
    base = TellOnce

    def render(self, src: Path) -> tuple[str, dict]:
        _, mp, _, _, _ = _lib()
        pub = mp.Publication.from_json((src / "frozen.json").read_text(), expected_namespace=NAMESPACE)
        rules = list(pub.active_snapshot.rules)
        render = sys.modules["rule_selection"].render_rule
        text = "\n\n".join(render(r) for r in rules)
        body = ("# Memory\n\nRequirements learned from what this developer asked for in earlier sessions "
                "(the full TellOnce rule library for this developer).\n\n"
                + (f"learned_requirements:\n{text}\n\nmemory_instruction: {_contract()}\n" if rules
                   else "(no requirements learned yet)\n"))
        return body, {"n_notes": len(rules), "n_rules": len(rules)}


class PSkillsMem(_Wrap):
    method = "pskills_mem"
    version = "1"
    base = PSkills

    def render(self, src: Path) -> tuple[str, dict]:
        md = (src / "skills" / "developer-preferences" / "SKILL.md").read_text()
        md = re.sub(r"\A---\n.*?\n---\n+", "", md, count=1, flags=re.S).strip()
        body = ("# Memory\n\nPersonal working preferences of this developer, learned from their earlier sessions "
                "(the personalized-skills file). They apply at the start of any task.\n\n" + md + "\n")
        return body, {"n_notes": 1}


HEADER_INLINE = (
    "# Memory\n\nPreferences of this developer, from their earlier requests, grouped by when they matter. Each line "
    "gives the decision, what they asked for, how sure we are that it still holds, and their own latest words.\n"
    "[confidence: high] = apply it directly, without asking or announcing it. "
    "[confidence: medium] = apply it, and say in one sentence that you did so because they asked before "
    "(\"As you asked before, …\"), so they can correct it. "
    "[confidence: low] = this choice often changes: do not follow it by default. Use it as background, let the current request "
    "and situation decide, and do not ask only because of this line.\n")


def _first_sentence(t: str) -> str:
    t = " ".join(t.split())
    return t.split(". ")[0].rstrip(".") if t else ""


def _rules(recs: list[dict], fallback: str = "") -> str:
    """Every distinct rule in `recs`, latest first, each with the condition it was stated under."""
    out: dict[tuple[str, str], str] = {}
    for r in reversed(recs):
        rule, cond = (r.get("rule") or fallback or f'"{r["evidence"]}"').rstrip(". "), r["condition"]
        out.setdefault((rule.lower(), cond.lower()), rule + (f" (when: {cond})" if cond else ""))
    return "; ".join(out.values())


class OursConfInline(_Wrap):
    """ours_conf without topic notes: one line per (phase, dimension) cell inside MEMORY.md (user request 2026-12-17).
    Same labels, sides and confidence tiers as `ours_conf`. Each line keeps the cue (the decision), the chosen side
    with its tier, every distinct rule the developer stated for that side with its condition (or the side's
    definition), how often and when it was stated, and the latest quote. A low-confidence cell is background: if the
    developer took several sides, each is listed with its rules and latest quote, and none is named as preferred. The
    tier instruction is stated once in the header, not per note."""

    method = "ours_conf_inline"
    version = "3"  # 2: no doubled periods; 3: all rules and conditions of the side, low cells as background
    base = OursConfInject

    def render(self, src: Path) -> tuple[str, dict]:
        lines = [(c["phase"], self.line(c)) for c in self.cells(src)]
        body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(v) + "\n" for ph in PHASES
                       if (v := [ln for p, ln in lines if p == ph]))
        return self.header + (body or "\n(no preferences recorded yet)\n"), {"n_notes": len(lines)}

    header = HEADER_INLINE

    def cells(self, src: Path) -> list[dict]:
        return list(json.loads((src / "cells.json").read_text()).values())

    def line(self, c: dict) -> str:
        return inline_line(c)


def inline_line(c: dict, tiers: bool = True) -> str:
    """One cell as one line. `tiers=False` (ablation): the latest side, and no confidence anywhere."""
    _, sides = _codebook()
    dim, recs = c["dimension"], c["records"]

    def tag(t: str) -> str:
        return f" [confidence: {t}]" if tiers else ""
    if c["specific"]:
        groups: dict[str, dict] = {}
        for r in recs:
            groups[r["evidence"]] = r
        rules = "; ".join((r.get("rule") or f'"{e}"').rstrip(".") + (f" (when: {r['condition']})" if r["condition"] else "")
                          for e, r in groups.items())
        return f"- **Project rules**{tag('medium')} — follow these where they fit: {rules}"
    sc, everything = c["score"], c["all_records"]
    cue = DIM_DECIDE.get(dim, dim).capitalize()

    def rules_of(side: str) -> str:
        what = _rules([r for r in everything if r["side"] == side], _first_sentence(sides.get(dim, {}).get(side, "")))
        return what.rstrip(". ") + ". " if what else ""
    if tiers and sc["tier"] == "low" and len({r["side"] for r in recs}) > 1:
        parts = []
        for side in dict.fromkeys(r["side"] for r in reversed(recs)):  # most recently stated side first
            mine = [r for r in recs if r["side"] == side]
            parts.append(f"{side}, said {len(mine)}× (last {mine[-1]['time'][:10]}): {rules_of(side)}"
                         f"\"{mine[-1]['evidence']}\"")
        objs = "/".join(dict.fromkeys(r["object"] for r in everything))
        return f"- **{dim}** ({objs}) — {cue}: **no settled side**{tag('low')}. " + " | ".join(parts)
    side = sc["side"] if tiers else sc["latest_side"]
    mine = [r for r in recs if r["side"] == side]
    objs = "/".join(dict.fromkeys(r["object"] for r in everything if r["side"] == side))
    return (f"- **{dim}** ({objs}) — {cue}: **{side}**{tag(sc['tier'])}. "
            f"{rules_of(side)}Said {len(mine)}× (last {mine[-1]['time'][:10]}): \"{mine[-1]['evidence']}\"")


class InlineNoConf(OursConfInline):
    """Ablation: no confidence. Every cell gives the side stated last and is applied directly; nothing says how sure
    we are, and cells that would be low are not told apart. Phases, rules and delivery as in `ours_conf_inline`."""

    method = "inline_noconf"
    version = "1"
    header = ("# Memory\n\nPreferences of this developer, from their earlier requests, grouped by when they matter. "
              "Each line gives the decision, what they asked for, and their own latest words.\n"
              "Apply them directly, without asking or announcing it.\n")

    def line(self, c: dict) -> str:
        return inline_line(c, tiers=False)


class InlineNoPhase(OursConfInline):
    """Ablation: no phases. One cell per dimension over all phases, no phase headings, and a confidence computed the
    same way from a population table with the phases merged (confidence_table_dim.csv)."""

    method = "inline_nophase"
    version = "1"
    header = HEADER_INLINE.replace(", grouped by when they matter", "")

    def key(self, point: ReplayPoint, history: History) -> str:
        return hashlib.sha256((super().key(point, history) + TABLE_DIM.read_text()).encode()).hexdigest()

    def cells(self, src: Path) -> list[dict]:
        by_dim: dict[str, list[dict]] = {}
        for c in super().cells(src):
            by_dim.setdefault(c["dimension"], []).extend(c["records"] if c["specific"] else c["all_records"])
        out = []
        for dim in sorted(by_dim, key=_codebook()[0].index):
            recs = sorted(by_dim[dim], key=lambda r: (r["time"], r["turn_number"]))
            if dim == "Specific rule":
                out.append({"phase": "", "dimension": dim, "specific": True, "records": recs})
            else:
                seq = sequence(recs)
                out.append({"phase": "", "dimension": dim, "specific": False, "records": seq, "all_records": recs,
                            "score": score("", dim, seq, table_dim())})
        return out

    def render(self, src: Path) -> tuple[str, dict]:
        lines = [self.line(c) for c in self.cells(src)]
        return self.header + ("\n" + "\n".join(lines) + "\n" if lines else "\n(no preferences recorded yet)\n"), \
            {"n_notes": len(lines)}


class InlineNotes(OursConfInline):
    """Ablation: topic notes. The lines of `ours_conf_inline`, each in its own file; MEMORY.md is an index that gives
    the decision, the side and the confidence, and the agent opens the note itself (the `ours_conf` layout)."""

    method = "inline_notes"
    version = "1"
    header = HEADER_INLINE.replace(
        "Each line gives the decision, what they asked for, how sure we are that it still holds, and their own latest words.",
        "Each line gives the decision, what they asked for and how sure we are that it still holds, and links to a note "
        "with the details and their own latest words. Open a note when it matches what you are about to do.")

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        meta = super().build(point, history, out)
        for c in self.cells(Path(meta["source_build"])):
            cue = f"{PHASE_WHEN[c['phase']]}, {dim_trigger(c['dimension'], c['records'])}"
            f = self.file(c)
            (out / "memory" / f).write_text(f"---\nname: {f[:-3]}\ndescription: {cue}\nmetadata:\n  type: feedback\n"
                                            f"---\n\n{PHASE_WHEN[c['phase']]}:\n{inline_line(c)}\n")
        return {**meta, "memory_chars": sum(len(f.read_text()) for f in (out / "memory").glob("*.md"))}

    @staticmethod
    def file(c: dict) -> str:
        return f"{_slug(c['phase'])}--{_slug(c['dimension'])}.md"

    def line(self, c: dict) -> str:
        cue = f"- [{c['dimension']}]({self.file(c)}) — {dim_trigger(c['dimension'], c['records'])} · "
        if c["specific"]:
            n = len({r["evidence"] for r in c["records"]})
            return cue + f"{n} rule{'s' * (n != 1)} [confidence: medium]"
        sc = c["score"]
        settled = sc["tier"] != "low" or len({r["side"] for r in c["records"]}) == 1
        return cue + f"{sc['side'] if settled else 'no settled side'} [confidence: {sc['tier']}]"
