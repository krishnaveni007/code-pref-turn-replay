"""Codex / OpenCode transcripts converted to Claude Code entries (tre.replay.native)."""

from __future__ import annotations

import pytest

from tre.replay.native import claude_lines


@pytest.fixture(scope="module")
def noncc(eval_points):
    return [p for p in eval_points if p.agent != "Claude Code"]


def _blocks(e):
    c = e["message"]["content"]
    return c if isinstance(c, list) else []


def test_turn_starts_at_the_developers_message_and_tools_pair(noncc):
    assert len(noncc) == 43
    for p in noncc:
        n = claude_lines(p)
        s, e = n.turn_range
        assert n.context_range[1] == s and n.context_range[0] <= s < e <= len(n.lines)
        first = n.lines[s]
        assert first["type"] == "user" and isinstance(first["message"]["content"], str)
        assert " ".join(p.user_message.split())[:60] in " ".join(first["message"]["content"].split()), p.point_id
        uses = [b["id"] for x in n.lines for b in _blocks(x) if b.get("type") == "tool_use"]
        results = {b["tool_use_id"] for x in n.lines for b in _blocks(x) if b.get("type") == "tool_result"}
        assert set(uses) <= results, p.point_id


def test_restored_context_holds_nothing_from_the_turn_or_later(noncc):
    for p in noncc:
        n = claude_lines(p)
        a, b = n.context_range
        ctx = " ".join(str(x["message"]["content"]) for x in n.lines[a:b])
        for m in (p.user_message, p.next_user_message):
            m = " ".join((m or "").split())[:80]
            if len(m) >= 40:
                assert m not in " ".join(ctx.split()), p.point_id
        assert all(x["timestamp"] <= p.turn_time.isoformat().replace("+00:00", "Z") or not x["timestamp"]
                   for x in n.lines[a:b] if x["timestamp"][:4].isdigit()), p.point_id
