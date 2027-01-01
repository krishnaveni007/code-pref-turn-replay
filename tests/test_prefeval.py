"""Preference eval: scoring, unit splitting, blinding, rubric hashes and the report (no model calls)."""

import json
import sqlite3

import pytest

from tre.prefeval import build, evidence, judge, report, share
from tre.prefeval import units as un
from tre.prefeval.common import fill

R = {"version": "pref_v2", "point_id": "x::t1", "user_id": "u", "trigger": "correction", "replay_message": "do it",
     "preferences": [{"id": "p1", "memory_needed": "a", "what": "a", "when": "always", "testable": "yes"},
                     {"id": "p2", "memory_needed": "b", "what": "b", "when": "in tests", "testable": "if_reached"},
                     {"id": "p3", "memory_needed": "c", "what": "c", "when": "later", "testable": "no"}],
     "criteria": [{"id": "c1", "preference_id": "p1", "kind": "do", "text": "t", "applies_when": "always"},
                  {"id": "c2", "preference_id": "p1", "kind": "avoid", "text": "t", "applies_when": "x"},
                  {"id": "c3", "preference_id": "p2", "kind": "do", "text": "t", "applies_when": "y"}],
     "earlier": {"by_preference": {"p1": {"level": "full"}, "p2": {"level": "none"}}}}


def verdicts(a, b, c):
    return {"verdicts": [{"id": i, "verdict": v} for i, v in zip(("c1", "c2", "c3"), (a, b, c), strict=True)],
            "unneeded_question": {"applies": False}}


@pytest.mark.parametrize("v,want,score", [
    (("met", "met", "unmet"), {"p1": 1, "p2": 0}, 0.5),
    (("met", "unmet", "met"), {"p1": 0, "p2": 1}, 0.5),               # one unmet criterion fails the preference
    (("met", "not_reached", "not_reached"), {"p1": 1, "p2": None}, 1.0),  # an untested preference is left out
    (("not_reached",) * 3, {"p1": None, "p2": None}, None),
])
def test_preference_scores(v, want, score):
    got = judge.preference_scores(R, verdicts(*v))
    assert got == want and judge.mean(got.values()) == score


def g(group, pid="p1", what=True, when=True):
    return [{"group": group, "preference_id": pid, "what": what, "when": when}]


def test_recall_and_precision():
    groups = {"full": g("needed"), "part": g("needed", when=False), "opp": g("opposite"), "app": g("applies", None),
              "un": []}
    s = judge.side(R, groups, list(groups))
    assert s["recall"] == {"p1": 1.0, "p2": 0.0}
    assert (s["precision"], s["precision_turn"], s["n_opposite"]) == (0.4, 0.6, 1)
    assert judge.side(R, groups, ["part"])["recall"]["p1"] == 0.5
    assert judge.side(R, groups, ["opp"])["recall"]["p1"] == 0.0
    empty = judge.side(R, groups, [])
    assert empty["precision"] is None and empty["recall"]["p1"] == 0.0


def test_a_note_about_two_preferences_counts_for_both_but_is_one_note():
    groups = {"both": g("needed") + g("needed", "p2", when=False), "un": []}
    s = judge.side(R, groups, list(groups))
    assert s["recall"] == {"p1": 1.0, "p2": 0.5}
    assert (s["n_needed"], s["precision"], s["precision_turn"]) == (1, 0.5, 0.5)
    mixed = judge.side(R, {"x": g("needed") + g("opposite", "p2")}, ["x"])
    assert (mixed["n_needed"], mixed["n_opposite"], mixed["recall"]["p2"]) == (1, 1, 0.0)


def test_notes_are_listed_once_per_preference():
    def notes(*xs):
        return {"n_notes": 2, "notes": [{"n": n, "group": gr, "preference_id": p} for n, gr, p in xs]}
    ids = {"p1", "p2"}
    judge.check_notes(notes((1, "needed", "p1"), (1, "needed", "p2"), (2, "applies", None)), 2, ids)
    for bad in (notes((1, "needed", "p1"), (1, "opposite", "p1")), notes((1, "needed", "p1"), (1, "applies", None)),
                notes((1, "applies", None), (1, "applies", None)), notes((3, "applies", None)), notes((1, "needed", "p9"))):
        with pytest.raises(ValueError):
            judge.check_notes(bad, 2, ids)


def test_earlier_level():
    m = {"direction": "same", "what": True, "when": True}
    assert evidence.level([m]) == "full" and evidence.level([{**m, "when": False}]) == "partial"
    assert evidence.level([{**m, "direction": "opposite"}, {**m, "what": False}]) == "none"


NOTE = """---
name: a
metadata:
  dimension: {dim}
  phase: delivering
---

{body}

**Why:** said on 2026-01-01: "quote"
"""


def test_note_units():
    one = un.note_units(NOTE.format(dim="Autonomy", body="During delivering: ask first.\n\nAs a rule: ask before pushing."))
    assert one == ["During delivering: ask first. As a rule: ask before pushing."]
    many = un.note_units(NOTE.format(dim="Specific rule", body="Rules:\n- Use tabs. (said 3×)\n- No em dashes."))
    assert many == ["During delivering: Use tabs.", "During delivering: No em dashes."]


def test_index_line_states_the_side_or_is_a_pointer():
    s = "- [Autonomy](d--a.md) — before deciding whether to ask · medium: ask first"
    assert un.index_line(s, "When delivering:") == "When delivering: before deciding whether to ask: ask first"
    assert un.index_line("- [Specific rule](x.md) — follow the project rules about git · medium: 5 rules", "") is None


def test_inline_units_split_rules_and_hide_the_tier():
    us = un.inline_units("When editing:\n- **Autonomy** (x) — Whether to ask: **ask** [high]. Ask. Said 2× (last 2026-01-01): \"ask\"\n"
                         "- **Project rules** [medium] — follow these where they fit: Use A; Never B")
    assert len(us) == 3 and "[high]" not in us[0] and "Said" not in us[0]
    assert us[1:] == ["When editing: Use A", "When editing: Never B"]


def test_skill_units_skip_examples():
    md = "---\nname: x\n---\n# P\n## Commits\n- Small commits.\n## Representative examples\n- \"hey\"\n"
    assert un.skill_units(md) == ["Commits: Small commits."]


def test_stored_mem0_and_tellonce(tmp_path):
    (tmp_path / "store").mkdir()
    db = sqlite3.connect(tmp_path / "store" / "history.db")
    db.execute("create table history (memory_id text, old_memory text, new_memory text, event text)")
    db.executemany("insert into history values (?,?,?,?)", [("1", "", "likes a", "ADD"), ("2", "", "likes b", "ADD"),
                                                            ("1", "likes a", "likes c", "UPDATE"), ("2", "likes b", "", "DELETE")])
    db.commit()
    db.close()
    assert un.stored("mem0", tmp_path) == ["likes c"]
    (tmp_path / "frozen.json").write_text(json.dumps({"snapshot": {"rules": [
        {"atomic_id": "r1", "rule_text": "Do x.", "applies_when": "in y", "does_not_apply_when": "(none)"}]}}))
    assert un.stored("tellonce_select", tmp_path) == ["Do x. Applies when: in y."]


def test_only_the_methods_own_files_count_as_delivered():
    def item(route, source):
        return un._method_item({"route": route, "source": source, "text": ""})
    assert item("invoked skill", "developer-preferences") and not item("invoked skill", "pr-feedback")
    assert item("opened file", "Read /logs/agent/sessions/projects/-app/memory/a.md")
    assert not item("opened file", "Read /app/CLAUDE.md") and item("hook context", "UserPromptSubmit")


def test_blind_drops_memory_reads_only():
    log = ("[agent says] hi\n[tool] Read /home/agent/.claude/projects/-app/memory/a.md\n[tool] Read /app/memory/x.py\n"
           "[tool] Bash: cat /home/agent/.claude/projects/-app/memory/*.md\nsecond line\n[agent says] done")
    assert judge.blind(log) == "[agent says] hi\n[tool] Read /app/memory/x.py\n[agent says] done"


def test_digest_follows_what_is_scored():
    a = share.digest(R)
    assert a == share.digest({**R, "cost_usd": 3, "defects": ["x"]})
    assert a != share.digest({**R, "criteria": R["criteria"][:2]})
    assert a != share.digest({**R, "label_assisted": True})


def test_quote_check_and_fill():
    assert build.quoted("Never  do … again", "never do that\nagain") and not build.quoted("no", "yes")
    with pytest.raises(KeyError):
        fill("pref_judge_v1", MESSAGE="x")


def row(cond, point, score, attempt=1, trig="correction", earlier="full", rec=1.0, sandbox="s"):
    mem = None if cond == "none" else {
        k: {"n_units": 4, "n_needed": 1, "n_applies": 1, "n_opposite": 0, "recall": {"p1": rec}, "precision": 0.25,
            "precision_turn": 0.5, "n_pointers": 0, "chars": 400} for k in ("stored", "delivered")}
    return {"model": "m", "condition": cond, "point_id": point, "attempt": attempt, "trigger": trig, "sandbox": sandbox,
            "trial": f"r/{cond}/{point}/{attempt}", "rubric_set": "z", "judge_model": "j", "judge_hashes": {},
            "score": score, "preferences": {"p1": score}, "earlier": {"p1": earlier},
            "unneeded_question": False, "memory": mem}


def test_report_averages_and_pairs():
    user = {"a1": "a", "a2": "a", "a3": "a", "b1": "b"}
    rows = [row("none", "a1", 0), row("none", "a2", 0), row("none", "a3", 0), row("none", "b1", 1)]
    rows += [row("mem0", "a1", 1), row("mem0", "a1", 0, attempt=2), row("mem0", "a2", 0, earlier="none", rec=0.0),
             row("mem0", "a3", None), row("mem0", "b1", 0, sandbox="other")]
    none, mem = report.table(report.check_rows(rows, "z"), user)
    assert none["score"] == 0.25 and none["user_level"] == 0.5
    assert mem["n_scored"] == 3 and mem["n_turns"] == 4 and mem["score"] == pytest.approx(0.1667, abs=1e-3)
    v = mem["vs_none"]
    assert v["n"] == 3 and v["helped"] == v["hurt"] == pytest.approx(1 / 3, abs=1e-3) and v["n_other_sandbox"] == 1
    assert mem["delivered_recall"] == 1.0 and mem["delivered_recall_n"] == 3  # a2 was never said before
    assert "pushback avoided" in report.markdown([none, mem], {"a": "D01", "b": "D02"})


def test_score_without_label_assisted_turns():
    rows = [row("none", "a", 1), row("none", "b", 0)]
    t = report.table(rows, {"a": "u", "b": "v"}, assisted={"b"})[0]
    assert (t["score"], t["core"], t["core_n"]) == (0.5, 1.0, 1)


def test_labelled_extract_must_give_a_testable_preference():
    x = {"id": "p1", "memory_needed": "m", "what": "a", "when": "b", "quote": "stop on failure", "testable": "yes", "fit": "clear"}
    check = build.check_labelled("please stop on failure")
    check({"preferences": [x]})
    for bad in ([], [{**x, "testable": "no"}], [{**x, "fit": "maybe"}], [{**x, "quote": "else"}]):
        with pytest.raises(ValueError):
            check({"preferences": bad})


def test_rows_from_other_rubrics_or_double_trials_are_refused():
    with pytest.raises(SystemExit):
        report.check_rows([row("none", "a", 1)], "other")
    with pytest.raises(SystemExit):
        report.check_rows([row("none", "a", 1), {**row("none", "a", 1), "trial": "r2/x"}], "z")
