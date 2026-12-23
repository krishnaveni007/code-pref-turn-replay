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
import re
import sys
from pathlib import Path

from tre.builders.base import build_cached
from tre.builders.memory_format import DIM_DECIDE, PHASE_WHEN, PHASES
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
    "gives the decision, the side they prefer, how sure we are, and their own latest words.\n"
    "[high] = apply it directly, without asking or announcing it. "
    "[medium] = apply it, and say in one sentence that you did so because they asked before "
    "(\"As you asked before, …\"), so they can correct it.\n")


def _first_sentence(t: str) -> str:
    t = " ".join(t.split())
    return t.split(". ")[0].rstrip(".") if t else ""


class OursConfInline(_Wrap):
    """ours_conf without topic notes: one line per (phase, dimension) cell inside MEMORY.md (user request 2026-12-17).
    Same labels, sides and confidence tiers as `ours_conf`; low-confidence cells stay out. Each line keeps the cue
    (the decision), the chosen side with its tier, the developer's rule sentence or the side's definition, how often
    and when it was stated, and the latest quote. The tier instruction is stated once in the header, not per note."""

    method = "ours_conf_inline"
    version = "2"  # 2: no doubled periods
    base = OursConfInject

    def render(self, src: Path) -> tuple[str, dict]:
        import json

        from tre.builders.memory_format import _codebook
        _, sides = _codebook()
        cells = json.loads((src / "cells.json").read_text())
        by_phase: dict[str, list[str]] = {ph: [] for ph in PHASES}
        n = 0
        for c in cells.values():
            ph, dim, recs = c["phase"], c["dimension"], c["records"]
            if c["specific"]:
                groups: dict[str, dict] = {}
                for r in recs:
                    groups[r["evidence"]] = r
                rules = "; ".join((r.get("rule") or f'"{e}"').rstrip(".") + (f" (when: {r['condition']})" if r["condition"] else "")
                                  for e, r in groups.items())
                by_phase[ph].append(f"- **Project rules** [medium] — follow these where they fit: {rules}")
                n += 1
                continue
            sc = c["score"]
            if sc["tier"] == "low":
                continue
            mine = [r for r in recs if r["side"] == sc["side"]]
            last = mine[-1]
            what = last.get("rule") or _first_sentence(sides.get(dim, {}).get(sc["side"], ""))
            objs = "/".join(dict.fromkeys(r["object"] for r in mine))
            by_phase[ph].append(
                f"- **{dim}** ({objs}) — {DIM_DECIDE.get(dim, dim).capitalize()}: **{sc['side']}** [{sc['tier']}]. "
                f"{what.rstrip('. ') + '. ' if what else ''}Said {len(mine)}× (last {last['time'][:10]}): \"{last['evidence']}\"")
            n += 1
        body = "".join(f"\n## {ph}\n{PHASE_WHEN[ph]}:\n" + "\n".join(v) + "\n" for ph, v in by_phase.items() if v)
        return HEADER_INLINE + (body or "\n(no preferences recorded yet)\n"), {"n_notes": n}
