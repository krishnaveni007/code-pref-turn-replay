"""Split a method's memory into single preferences ("units"), for what it stored and what reached the agent.

A unit is one preference, however the method packs it: one topic note, one rule in a list, one skill bullet, one
selected rule, one Mem0 memory. Method names, confidence tiers and counts are stripped, so the judge cannot tell methods
apart by format. Pointers that state no preference (an index line "5 project rules about git", a skill's description)
are not units; they are counted in `n_pointers`.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from tre.judge.evidence import delivered_context

NOTES = ("ours", "ours_pool", "ours_conf")
INLINE = ("ours_conf_inline", "inline_noconf", "inline_nophase", "inline_plus")
INLINE_NOTES = ("inline_notes",)  # the same lines, one per topic file, behind an index
MEMORY_NOTE = ("stickypref_memory_note",)  # topic notes behind an index that only says when to open them
SKILL = ("pskills_skill",)
RULES = ("tellonce_select",)
MEM0 = ("mem0",)
NATIVE = ("cc_native",)
SKILL_NAME = "developer-preferences"  # the skill Personalized Skills installs
SUPPORTED = NOTES + INLINE + INLINE_NOTES + MEMORY_NOTE + SKILL + RULES + MEM0 + NATIVE
_HEAD = re.compile(r"(?:When |At any point).*:\s*$")  # the line under a phase heading that says when it applies
_BULLET = re.compile(r"^\s*[-*] ")
_TIER = re.compile(r"\s*\[(?:confidence: )?(high|medium|low|stable|neutral)\]", re.I)


def _one(s: str) -> str:
    return " ".join(s.split())


def _body(md: str) -> str:
    return re.sub(r"\A---\n.*?\n---\n+", "", md, count=1, flags=re.S)


def _front(md: str, key: str) -> str:
    m = re.search(rf"^{key}:\s*(.+)$", md, re.M)
    return m.group(1).strip().strip('"') if m else ""


def note_units(md: str) -> list[str]:
    """A topic note: its bullets if it is a list of project rules, else the note's statement and rule as one unit."""
    rule = _body(md).split("**Why:**")[0]
    if _front(md, "  dimension").lower() == "specific rule":
        phase = _front(md, "  phase") or _front(md, "  stage")
        return [_one(f"During {phase}: " + re.sub(r"\s*\(said \d+×\)", "", b)) for b in re.findall(r"^- (.+)$", rule, re.M)]
    return [_one(rule)] if rule.strip() else []


def index_line(line: str, heading: str) -> str | None:
    """What a MEMORY.md index line itself tells the agent (None for a pointer that names no preference)."""
    m = re.match(r"- \[(.+?)\]\((.+?)\) — (.+?) · (?:high|medium|low|stable|neutral): (.+)$", line)
    if not m or re.match(r"\d+ rules?$", m.group(4).strip()):
        return None
    return _one(f"{heading} {m.group(3)}: {m.group(4)}")


def inline_index_unit(line: str, heading: str) -> str | None:
    """What an index line of INLINE_NOTES tells the agent by itself (None: no preference named)."""
    m = re.match(r"- \[.+?\]\(.+?\) — (.+?) · (.+?) \[confidence: \w+\]$", line)
    if not m or re.match(r"\d+ rules?$|no settled side$", m.group(2)):
        return None
    return _one(f"{heading} {m.group(1)}: {m.group(2)}")


def inline_units(md: str) -> list[str]:
    out, head = [], ""
    for ln in md.splitlines():
        if _HEAD.match(ln):
            head = ln.strip()
        elif ln.startswith("- **"):
            t = re.sub(r"\s*Said \d+× \(last [\d-]+\):", " Their words:", _TIER.sub("", ln[2:]))
            m = re.match(r"\*\*Project rules\*\*.*?— follow these where they fit: (.+)$", t)
            out += [_one(f"{head} {r}") for r in m.group(1).split("; ") if r.strip()] if m else [_one(f"{head} {t}")]
    return out


def memory_note_units(md: str, when: str) -> list[str]:
    """A StickyPref-memory-note note: one unit per section or project rule. `when` is the note's line in MEMORY.md.
    How sure the note is and its "Done when" line (our wording, not the developer's) are left out."""
    topic, out = _front(md, "description"), []
    parts = re.split(r"^## (.+)$", _body(md), flags=re.M)
    if len(parts) == 1:
        return [_one(f"{when}: {b}") for b in re.findall(r"^- (.+)$", md, re.M)]
    for head, sec in zip(parts[1::2], parts[2::2], strict=True):
        keep = []
        for ln in sec.strip().splitlines():
            if m := re.match(r"\*\*(?:Sometimes: )?(.+?)\*\*", ln):
                keep.append(m.group(1))
            elif ln.startswith("- ") or ln == "Their words:":
                keep.append(re.sub(r"^- (?:[\d-]{10}: )?", "", ln).rstrip(".") + ("" if ln.endswith(":") else "."))
        out.append(_one(f"{head}: {topic}. " + " ".join(keep)))
    return out


def _index(mem: Path) -> list[tuple[Path, str]]:
    """(note, when to open it) for each line of a MEMORY_NOTE index."""
    return [(mem / f, w[0].upper() + w[1:]) for f, w in
            re.findall(r"^- \[.+?\]\((.+?\.md)\) — (.+)$", (mem / "MEMORY.md").read_text(), re.M)]


def skill_units(md: str) -> list[str]:
    out, head = [], ""
    for ln in _body(md).splitlines():
        if ln.startswith("#"):
            head = ln.lstrip("# ").strip()
        elif re.match(r"\s*[-*] ", ln) and not head.lower().startswith("representative example"):
            out.append(_one(f"{head}: {_BULLET.sub('', ln)}"))
    return out


def rule_text(r: dict) -> str:
    t = r["rule_text"]
    for k, lab in (("applies_when", "Applies when"), ("condition", "Condition"), ("does_not_apply_when", "Does not apply when")):
        if r.get(k) and r[k] != "(none)":
            t += f" {lab}: {r[k]}."
    return _one(t)


def native_units(md: str) -> list[str]:
    out, head = [], ""
    for ln in _body(md).splitlines():
        if ln.startswith("#"):
            head = ln.lstrip("# ").strip()
        elif ln.strip():
            out.append(_one(f"{head}: {_BULLET.sub('', ln)}"))
    return out


def memory_dir(cond_dir: Path) -> Path:
    """The learned memory: the test-time folder of TellOnce and Mem0 names it in build_dir."""
    meta = cond_dir / "meta.json"
    b = json.loads(meta.read_text()).get("build_dir") if meta.exists() else None
    if not b:
        return cond_dir
    if Path(b).exists():
        return Path(b)
    here = cond_dir.parents[2] / "memory" / Path(b).parent.name / Path(b).name  # built on another machine
    if not here.exists():
        raise FileNotFoundError(f"learned memory not found: {b}")
    return here


def stored(cond: str, cond_dir: Path) -> list[str]:
    d = memory_dir(cond_dir)
    if cond in NOTES:  # not_installed/ holds the notes withheld for low confidence: stored, never delivered
        fs = [f for sub in ("memory", "not_installed") for f in sorted((d / sub).glob("*.md")) if f.name != "MEMORY.md"]
        return [u for f in fs for u in note_units(f.read_text())]
    if cond in INLINE:
        return inline_units((d / "memory" / "MEMORY.md").read_text())
    if cond in INLINE_NOTES:
        return [u for f in sorted((d / "memory").glob("*.md")) if f.name != "MEMORY.md" for u in inline_units(f.read_text())]
    if cond in MEMORY_NOTE:
        return [u for f, w in _index(d / "memory") for u in memory_note_units(f.read_text(), w)]
    if cond in SKILL:
        return [u for f in sorted((d / "skills").glob("*/SKILL.md")) for u in skill_units(f.read_text())]
    if cond in RULES:
        return [rule_text(r) for r in json.loads((d / "frozen.json").read_text())["snapshot"]["rules"]]
    if cond in MEM0:
        db = sqlite3.connect(f"file:{d / 'store' / 'history.db'}?mode=ro", uri=True)
        try:
            rows = db.execute("select memory_id, new_memory, event from history order by rowid").fetchall()
        finally:
            db.close()
        mem: dict[str, str] = {}
        for i, text, ev in rows:
            if ev == "DELETE":
                mem.pop(i, None)
            else:
                mem[i] = _one(text or "")
        return [m for m in mem.values() if m]
    if cond in NATIVE:
        return [u for f in sorted((d / "memory").glob("**/*.md")) for u in native_units(f.read_text())]
    raise ValueError(f"no unit parser for condition {cond}")


def delivered(cond: str, cond_dir: Path, trial: Path, message: str) -> dict:
    """{"units", "n_pointers", "chars"}: what the agent actually got in this turn, from the trial's own transcript."""
    ctx = [d for d in delivered_context(trial, message, n_chars=1_000_000) if _method_item(d)]
    opened = [d for d in ctx if d["route"] == "opened file" and d["text"] != "(no result recorded)"]
    chars = sum(len(d["text"]) for d in ctx)
    units, pointers = [], 0
    if cond in NOTES:
        mem, head = cond_dir / "memory", ""
        for ln in (mem / "MEMORY.md").read_text().splitlines() if (mem / "MEMORY.md").exists() else []:
            if _HEAD.match(ln):
                head = ln.strip()
            m = re.match(r"- \[.+?\]\((.+?\.md)\)", ln)
            if not m:
                continue
            f = mem / m.group(1)
            if any(m.group(1) in d["source"] for d in opened) or any(_opened_body(f, d["text"]) for d in opened):
                units += note_units(f.read_text())
            elif u := index_line(ln, head):
                units.append(u)
            else:
                pointers += 1
    elif cond in INLINE:
        units = stored(cond, cond_dir)
    elif cond in INLINE_NOTES:
        mem, head = cond_dir / "memory", ""
        for ln in (mem / "MEMORY.md").read_text().splitlines():
            if _HEAD.match(ln):
                head = ln.strip()
            if not (m := re.match(r"- \[.+?\]\((.+?\.md)\)", ln)):
                continue
            md = (mem / m.group(1)).read_text()
            if any(m.group(1) in d["source"] or md.strip().splitlines()[-1][:200] in d["text"] for d in opened):
                units += inline_units(md)
            elif u := inline_index_unit(ln, head):
                units.append(u)
            else:
                pointers += 1
    elif cond in MEMORY_NOTE:
        for f, w in _index(cond_dir / "memory"):
            md = f.read_text()
            front = (f"name: {f.stem}", f"description: {_front(md, 'description')}")  # e.g. `cat a b`
            if any(f"/{f.name}" in d["source"] or all(x in d["text"] for x in front) for d in opened):
                units += memory_note_units(md, w)
            else:
                pointers += 1
    elif cond in SKILL:
        loaded = any(d["route"] == "invoked skill" for d in ctx) or any("SKILL.md" in d["source"] for d in opened)
        units, pointers = (stored(cond, cond_dir), 0) if loaded else ([], 1)
    elif cond in RULES:
        rules = {r["atomic_id"]: r for r in json.loads((memory_dir(cond_dir) / "frozen.json").read_text())["snapshot"]["rules"]}
        for d in ctx:
            if d["route"] == "hook context":
                units += [rule_text(rules[i]) for i in re.findall(r"^\[([\w.\-]+)@\d+\]", d["text"], re.M) if i in rules]
    elif cond in MEM0:
        for d in ctx:
            if d["route"] == "hook context" and "Memories about this user" in d["text"]:
                units += [_one(x) for x in re.split(r"\n- ", "\n" + d["text"].split("\n", 1)[-1]) if x.strip()]
    elif cond in NATIVE:
        idx = cond_dir / "memory" / "MEMORY.md"
        units = native_units(idx.read_text()) if idx.exists() else []
        for f in sorted((cond_dir / "memory").glob("**/*.md")):
            if f != idx and any(f.name in d["source"] for d in opened):
                units += native_units(f.read_text())
    else:
        raise ValueError(f"no unit parser for condition {cond}")
    return {"units": list(dict.fromkeys(units)), "n_pointers": pointers, "chars": chars}


def _method_item(d: dict) -> bool:
    """Not the developer's own skills and CLAUDE.md, which every condition gets."""
    if d["route"] in ("invoked skill", "skill description"):
        return d["source"] == SKILL_NAME
    if d["route"] == "opened file":
        return "/-app/memory" in d["source"] or f"/{SKILL_NAME}" in d["source"]
    return d["route"] != "hook feedback"


def _opened_body(f: Path, text: str) -> bool:
    """The note's rule sentence is in what a memory read returned (e.g. `cat memory/*.md`)."""
    if not f.exists():
        return False
    us = [x.strip() for x in _body(f.read_text()).split("**Why:**")[0].splitlines() if len(x.strip()) > 40]
    return bool(us) and us[0] in text
