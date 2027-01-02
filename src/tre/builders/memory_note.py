"""stickypref_memory_note (StickyPref-memory-note): StickyPref's labels and confidence as an index plus topic notes.

Same labelled history and confidence as `ours_conf_inline`; only the memory text differs (no extra model calls).

  memory/MEMORY.md           one line per note: `- [<Topic>](<file>.md) — <when to open it>`. It never says what the
                             developer wants, so the agent has to open the note.
  memory/<dimension>.md      one note per codebook dimension. One section per (side, confidence): the moments it holds
                             for, the instruction, "Done when" (a result the agent can check), every rule, 3 quotes.
  memory/<object>-rules.md   the project rules ("Specific rule"), one note per kind of work
  memory/always-rules.md     the project rules stated for any point of the session

The wording tables below are ours and the same for every developer. Format and results: docs/STICKYPREF_MEMORY_NOTE.md
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from tre.builders.memory_format import PHASES, _slug
from tre.builders.memory_wrap import OursConfInline
from tre.data.models import History, ReplayPoint

ACQUIRE, ANALYSE, DECIDE, IMPLEMENT, DELIVER, GENERAL = PHASES
OTHER = None  # every phase a topic does not list

_PARTS = "when planning, scoping or building anything with more than one part"
# When to open a topic, by the phase the preference was stated in. Topics are listed in this order in MEMORY.md.
TRIGGERS: dict[str, dict[str | None, str]] = {
    "Autonomy": {
        ACQUIRE: "before asking the developer anything",
        ANALYSE: "after finding a problem or reviewing something, before acting on it",
        DECIDE: "before ending a reply with a question, a choice or an offer",
        IMPLEMENT: "before editing files or running commands, and again when the change is finished",
        DELIVER: "when finishing, reviewing or sharing work: commits, pushes, PRs, comments",
        GENERAL: "when the message is a question or an opinion"},
    "Preparation depth": {
        ACQUIRE: "before starting on existing code, specs or docs",
        ANALYSE: "when something is broken, keeps failing, or a new direction is discussed",
        DECIDE: "before settling on an approach",
        IMPLEMENT: "before the first edit of any task, small fixes included",
        DELIVER: "before preparing a release or PR",
        GENERAL: "at the start of any task"},
    "Scope of changes": {
        ACQUIRE: "when asked about the code",
        ANALYSE: "before proposing a change or fix",
        DECIDE: "when deciding what to include",
        IMPLEMENT: "before editing any existing file, docs included",
        DELIVER: "before committing or opening a PR",
        GENERAL: "at the start of any task"},
    "Ordering": {OTHER: _PARTS, DELIVER: "when shipping several changes"},
    "Delegation": {
        ACQUIRE: "before researching or exploring",
        ANALYSE: "before researching, investigating or planning",
        DECIDE: "before starting work with several parts",
        IMPLEMENT: "before building a feature, carrying out a plan or fixing a list",
        DELIVER: "before reviewing or checking finished work",
        GENERAL: "at the start of any larger task"},
    "Amount of detail": {
        ACQUIRE: "before asking questions",
        ANALYSE: "before explaining a problem, plan or answer",
        DECIDE: "before presenting options",
        IMPLEMENT: "before explaining how something works, or writing comments, tests or docs",
        DELIVER: "before writing a commit message, PR title or PR description",
        GENERAL: "before writing any reply in chat, summaries included"},
    "Granularity": {OTHER: _PARTS, DELIVER: "before committing or opening a PR"},
    "Workspace isolation": {OTHER: "before the first edit of any task", DELIVER: "before committing or pushing"},
    "Verification rigor": {
        ACQUIRE: "before relying on something you have not checked",
        ANALYSE: "before stating a cause, comparing numbers or results, or checking finished work",
        DECIDE: "before recommending an option",
        IMPLEMENT: "before building or fixing code, so you know how it must be checked",
        DELIVER: "before reporting work as done",
        GENERAL: "before claiming something works"},
    "Reuse": {OTHER: "before adding new code to this project"},
    "Design complexity": {OTHER: "before proposing or building a solution"},
    "Backward compatibility": {OTHER: "before changing how existing code, commands or data work"},
    "Format convention": {OTHER: "when writing commit messages, PR text or reports"},
    "Error handling": {OTHER: "when writing code that can fail"},
    "AI attribution": {OTHER: "before writing a commit message or PR text"},
    "Named tool or model": {OTHER: "before choosing or running a tool, library, model or skill"},
}
# Project rules, by what they are about: (file, title, when to open it)
RULES: dict[str, tuple[str, str, str]] = {
    "code": ("code-rules", "Code rules", "before writing, fixing or changing code"),
    "user interface and product": ("ui-rules", "UI and product rules",
                                   "before any work on a screen, component, style or text the user sees"),
    "documentation and written text": ("writing-rules", "Writing rules",
                                       "before writing docs, specs, PR text or any other text"),
    "the work and its execution": ("workflow-rules", "Workflow rules", "at the start of any task in this project"),
    "version control": ("git-rules", "Git rules", "before any commit, branch, push or PR"),
    "tests and verification": ("test-rules", "Test rules", "before writing, running or fixing tests"),
    "tools, models and environment": ("environment-rules", "Tools and environment rules",
                                      "before running commands, servers, builds or deploys"),
    "messages to the developer": ("reply-rules", "Reply rules", "before replying"),
}
ALWAYS = ("always-rules", "Rules that always apply", "at the start of every turn, questions included")

# Codebook side -> (instruction, "Done when").
SIDES: dict[str, tuple[str, str]] = {
    "ask or leave it to the developer": (
        "Stop and ask before you do this, or leave it to them.",
        "you stopped before this step and the developer decided."),
    "proceed on its own": (
        "Go ahead without asking.", "you made the choice yourself and did not end with a question about it."),
    "plan or investigate first": (
        "Investigate and write out a plan before your first edit.",
        "your message before the first edit says what is wrong or wanted, what you will change, and why that approach. "
        "Saying \"I'll read the files first\" is not a plan."),
    "start right away": ("Start the work right away.", "you began without writing out a plan first."),
    "minimal, only what was asked": (
        "Change only what was asked; leave everything else alone.",
        "nothing in your proposal or diff goes beyond the request, including extras you only suggest."),
    "inspect only, no changes": (
        "Look and report; don't change anything.", "you reported what you found and changed no files."),
    "go beyond the request": (
        "Also fix related problems you find.",
        "you also looked for the same problem elsewhere and fixed or reported it."),
    "one at a time": (
        "Finish each item before starting the next.", "each item was finished and checked before the next one began."),
    "in parallel": ("Work on the items at the same time.", "independent items ran at the same time."),
    "tests before implementation": ("Write the tests first.", "the tests existed before the code."),
    "implementation before tests": (
        "Write the code first, then the tests.", "the code came first and the tests followed."),
    "delegate to subagents or a team": (
        "Hand the work to subagents.", "subagents did the work and you combined their results."),
    "do it directly": ("Do the work yourself; don't use subagents.", "no subagents were used."),
    "concise": (
        "Keep it short and simple.",
        "every line is something the developer needs; reasons and background are left out unless they asked. If it is "
        "longer than it has to be, cut it before sending."),
    "detailed": ("Explain fully, step by step.", "what changed, why, and how are all covered."),
    "small separate units": ("Use one commit, PR or step per item.", "each commit, PR or step holds one item."),
    "one consolidated unit": ("Put everything in one commit or PR.", "it is all in one commit or PR."),
    "stacked or split pull requests": (
        "Split the work into separate or stacked pull requests.", "each pull request can be reviewed on its own."),
    "new branch or worktree": ("Work on a new branch or worktree.", "your edits are on a new branch or worktree."),
    "current branch or main": ("Stay on the current branch.", "you created no new branch."),
    "thorough": (
        "Check everything, and run the tests, before saying it works.",
        "you ran the checks and say what passed and what you could not check."),
    "light or skipped": ("Keep checks minimal.", "you ran no more checks than needed."),
    "reuse existing code or libraries": (
        "Use what already exists; don't write your own.", "you looked for existing code and used it."),
    "write it yourself": ("Write it yourself; don't add a library for it.", "you added no new dependency for it."),
    "keep it simple": (
        "Use the simplest design that works.",
        "there is no part you could remove and still meet the request, in the proposal or the code."),
    "generalise for extension": (
        "Design it so it can be extended.", "a second case could be added without a rewrite."),
    "preserve compatibility": ("Don't break existing behaviour.", "existing callers and data still work."),
    "allow breaking changes": ("Breaking old behaviour is fine.", "you added no compatibility code."),
    "follow a fixed convention": ("Follow the format given below.", "the text matches the format below."),
    "free but meaningful": (
        "Use any format, as long as the text says something useful.", "the text says what changed and why."),
    "fail fast": ("Stop with a clear error.", "errors stop the work with a clear message."),
    "degrade gracefully": (
        "Recover or warn instead of crashing.", "the feature still works, or warns, when something fails."),
    "omit attribution": ("Don't credit the AI.", "no AI credit or co-author line appears."),
    "include attribution": ("Credit the AI.", "the AI credit line is there."),
    "a named tool, skill or library": (
        "Use the tool named below.", "you used the named tool, or said why you could not."),
    "a named model or reasoning effort": (
        "Use the model or effort level named below.", "the named model or effort was used."),
}
TIERS = {
    "high": "Do this by default.",
    "medium": "Do this unless the current request points the other way.",
    "low": "This may not always hold; the current request comes first.",
}
UNSETTLED = "They have gone both ways. Let the current request decide; do not ask only because of this."
CLASH = ("This developer wants different things at different moments. Use only the section whose moment matches what "
         "you are doing.")
NO_CLASH = "These do not conflict: more than one can apply at the same time."
COMPATIBLE = ({"minimal, only what was asked", "inspect only, no changes"},
              {"one at a time", "tests before implementation"}, {"one at a time", "implementation before tests"},
              {"a named tool, skill or library", "a named model or reasoning effort"})
RULES_INTRO = "Rules this developer gave for this project, newest first. Follow the ones that fit what you are doing."
HEADER = (
    "# Memory\n\nThis developer's preferences, one note per topic. The lines below say when a note matters, not what "
    "it says.\n"
    "1. Before your first reply, edit or command, read every note whose line matches the request or what you are about "
    "to do.\n"
    "2. Pick the few preferences that change what you do in this turn. A preference about how to work also covers what "
    "you propose, not only what you edit.\n"
    "3. Before you send your final message, check your work against the \"Done when\" line of each one, and fix what "
    "does not match.\n\n")


def trigger(dim: str, phase: str) -> str:
    t = TRIGGERS[dim]
    return t.get(phase) or t[OTHER]


def _rule(r: dict) -> str:
    return (r.get("rule") or r["evidence"]).rstrip(".") + (f" (when: {r['condition']})" if r["condition"] else "")


def _front(name: str, title: str) -> str:
    return f"---\nname: {name}\ndescription: {title}\nmetadata:\n  type: feedback\n---"


def _settled(c: dict) -> bool:
    return c["score"]["tier"] != "low" or len({r["side"] for r in c["records"]}) == 1


def topic_note(dim: str, cells: list[dict]) -> str:
    """One dimension. Cells with the same side and confidence share a section. A low cell with several sides lists each
    side, most recent first, and prefers none."""
    groups: dict[tuple, list[dict]] = {}
    for c in cells:
        ok = _settled(c)
        sides = (c["score"]["side"],) if ok else tuple(dict.fromkeys(r["side"] for r in reversed(c["records"])))
        groups.setdefault((sides, c["score"]["tier"], ok), []).append(c)
    out = [_front(_slug(dim), dim)]
    used = {s for sides, _, _ in groups for s in sides}
    if len(used) > 1:
        out.append("\n" + (NO_CLASH if any(used <= ok for ok in COMPATIBLE) else CLASH))
    for (sides, tier, ok), cs in groups.items():
        when = "; ".join(dict.fromkeys(trigger(dim, c["phase"]) for c in cs))
        out.append(f"\n## {when[0].upper()}{when[1:]}")
        for side in sides:
            do, done = SIDES[side]
            recs = [r for c in cs for r in c["all_records"] if r["side"] == side]
            recs.sort(key=lambda r: r["time"], reverse=True)
            out += [f"**{do}** {TIERS[tier]}", f"Done when: {done}"] if ok else [f"**Sometimes: {do}**"]
            out += ["What they asked for before:", *(f"- {x}" for x in dict.fromkeys(map(_rule, recs)))]
            out += ["Their words:", *(f"- {r['time'][:10]}: \"{r['evidence']}\"" for r in recs[:3])]
        if not ok:
            out.append(UNSETTLED)
    return "\n".join(out) + "\n"


def render_notes(cells: list[dict]) -> tuple[str, dict[str, str]]:
    """StickyPref cells -> (MEMORY.md, {file name: note})."""
    topics: dict[str, list[dict]] = defaultdict(list)
    rules: dict[str, list[dict]] = defaultdict(list)
    always: list[dict] = []
    for c in cells:
        if not c["specific"]:
            topics[c["dimension"]].append(c)
            continue
        for r in c["records"]:
            (always if c["phase"] == GENERAL else rules[r["object"]]).append(r)
    index, notes = [], {}

    def add_rules(spec: tuple[str, str, str], recs: list[dict]) -> None:
        name, title, when = spec
        index.append(f"- [{title}]({name}.md) — {when}")
        notes[f"{name}.md"] = (f"{_front(name, title)}\n\n{RULES_INTRO}\n"
                               + "\n".join(f"- {x}" for x in dict.fromkeys(map(_rule, reversed(recs)))) + "\n")
    if always:
        add_rules(ALWAYS, always)
    for dim in TRIGGERS:
        if dim not in topics:
            continue
        cs = sorted(topics[dim], key=lambda c: PHASES.index(c["phase"]))
        when = "; ".join(dict.fromkeys(trigger(dim, c["phase"]) for c in cs))
        index.append(f"- [{dim}]({_slug(dim)}.md) — {when}")
        notes[f"{_slug(dim)}.md"] = topic_note(dim, cs)
    for obj, recs in rules.items():
        if recs:
            add_rules(RULES[obj], recs)
    return HEADER + ("\n".join(index) or "(no preferences recorded yet)") + "\n", notes


class StickyPrefMemoryNote(OursConfInline):
    """An index that only says when a note matters, plus one note per topic (module docstring)."""

    method = "stickypref_memory_note"
    version = "1"

    def render(self, src: Path) -> tuple[str, dict]:
        index, notes = render_notes(self.cells(src))
        return index, {"n_notes": len(notes)}

    def build(self, point: ReplayPoint, history: History, out: Path) -> dict:
        meta = super().build(point, history, out)
        for name, text in render_notes(self.cells(Path(meta["source_build"])))[1].items():
            (out / "memory" / name).write_text(text)
        return {**meta, "notes_chars": sum(len(f.read_text()) for f in (out / "memory").glob("*.md"))}
