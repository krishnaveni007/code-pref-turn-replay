"""Replay layer: broker answers and misses, counters, recordings, static fidelity audit."""

from __future__ import annotations

import json
import socket
import threading

from tre.replay import blocked, recordings
from tre.replay.broker import Broker, counters


def _broker(tmp_path, recs, servers=None):
    env = {"repo": "o/r", "gh_login": "someone", "default_branch": "main",
           "mcp_servers": {"replay_web": {"name": "replay_web", "tools": dict(recordings.WEB_SCHEMAS)},
                           **(servers or {})}}
    (tmp_path / "env.json").write_text(json.dumps(env))
    (tmp_path / "recs.json").write_text(json.dumps(recs))
    return Broker(tmp_path / "env.json", tmp_path / "recs.json", "rec", tmp_path / "broker.jsonl")


def _mcp_rec(server, tool, inp, out, in_turn=True, line=10):
    return {"id": 0, "line": line, "in_turn": in_turn, "kind": "mcp", "server": server, "tool": tool, "input": inp,
            "output": out, "is_error": False}


def test_mcp_read_answers_from_recording_and_misses_without_overlap(tmp_path):
    srv = {"docs": {"name": "docs", "tools": {"query": {"type": "object"}}}}
    b = _broker(tmp_path, [_mcp_rec("docs", "query", {"q": "nextjs clerk auth"}, "RECORDED-ANSWER")], srv)
    hit = b.handle({"kind": "mcp", "server": "docs", "tool": "query", "input": {"q": "clerk auth nextjs setup"}})
    assert hit["content"][0]["text"] == "RECORDED-ANSWER" and not hit["isError"]
    miss = b.handle({"kind": "mcp", "server": "docs", "tool": "query", "input": {"zz": "unrelated-0000"}})
    assert miss["isError"]
    assert counters(tmp_path)["stub_misses"] == 1 and counters(tmp_path)["stub_hits"] == 1


def test_counters_and_canned_gh(tmp_path):
    b = _broker(tmp_path, [])
    b.log_path = tmp_path / "broker.jsonl"
    assert b.handle({"kind": "cli", "tool": "gh", "argv": ["auth", "status"]})["rc"] == 0
    web = {"url": "https://x.invalid", "prompt": ""}
    b.handle({"kind": "mcp", "server": "replay_web", "tool": "WebFetch", "input": web})
    (tmp_path / "git_ops.jsonl").write_text('{"op": "git-receive-pack"}\n')
    (tmp_path / "blocked.jsonl").write_text('{"host": "github.com"}\n{"host": "api.github.com"}\n')
    c = counters(tmp_path)
    assert (c["stub_hits"], c["stub_misses"], c["git_proxy_ops"], c["blocked_calls"]) == (1, 1, 1, 2)


def test_web_and_short_mcp_names_are_recorded():
    lines = [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "a", "name": "WebSearch", "input": {"query": "q"}},
            {"type": "tool_use", "id": "b", "name": "mcp__ide", "input": {}},
        ]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "R"}]}},
    ]
    recs = recordings.extract(lines, 0, 2, 0, None)
    assert [(r["server"], r["tool"]) for r in recs] == [("replay_web", "WebSearch"), ("ide", "")]
    assert recs[0]["output"] == "R" and recs[0]["in_turn"]


def test_blocked_listener_logs_host(tmp_path, monkeypatch):
    monkeypatch.setattr(blocked, "LOG", str(tmp_path / "blocked.jsonl"))
    a, b = socket.socketpair()
    t = threading.Thread(target=blocked.handle, args=(b, 80))
    t.start()
    a.sendall(b"GET / HTTP/1.1\r\nHost: api.github.com\r\n\r\n")
    t.join(5)
    assert json.loads((tmp_path / "blocked.jsonl").read_text())["host"] == "api.github.com"


def test_static_audit_matches_gate0_or_is_explained(points):
    from tre.replay import fidelity

    df = fidelity.static([p for p in points if p.agent == "Claude Code"])
    assert len(df) == 268
    assert set(df.status) <= {"ok", "ok_with_stubs", "excluded"}
    diff = fidelity.compare_with_gate0(df)
    assert "?" not in set(diff.explanation)
    assert set(df[df.in_eval_set].status) <= {"ok", "ok_with_stubs"}


def test_head_advance_rule_selects_the_gate2_points(eval_points):
    """The 20 Claude Code points of reports/gate2/head_lag.csv where the working tree is closer to the last pushed
    commit than to the pool's HEAD; the rule must pick exactly those (needs the blobless clones in cache/repos)."""
    import pandas as pd
    import pytest

    from tre import config
    from tre.replay import head

    ref = pd.read_csv(config.REPORTS / "gate2" / "head_lag.csv")
    want = set(ref[ref.advance_would_be_closer].run_key)
    repos = {p.repo_id for p in eval_points if p.run_key in want}
    clones = {r: config.CACHE / "repos" / r.replace("/", "__") for r in repos}
    if not all(c.exists() for c in clones.values()):
        pytest.skip("repo clones missing in cache/repos")
    got = {p.run_key for p in eval_points if p.repo_id in clones and head.decide(p, clones[p.repo_id])}
    assert got == want and len(want) == 20


def _gh_rec(argv, out, in_turn=True, line=10):
    return {"id": 0, "line": line, "in_turn": in_turn, "kind": "bash", "command": "gh " + " ".join(argv), "output": out,
            "is_error": False, "invocations": [{"tool": "gh", "argv": ["gh", *argv], "stdin": None}]}


def test_gh_numbered_calls_match_the_same_number_and_honour_json_jq(tmp_path):
    recs = [_gh_rec(["pr", "view", "1311", "--json", "number,title,body"],
                    json.dumps({"number": 1311, "title": "other", "body": "b"}))]
    b = _broker(tmp_path, recs)
    # another PR is a miss, not PR 1311's data
    assert b.handle({"kind": "cli", "tool": "gh", "argv": ["pr", "view", "1316", "--json", "title"]})["rc"] == 1
    # same number: projected to the requested fields, jq applied
    r = b.handle({"kind": "cli", "tool": "gh", "argv": ["pr", "view", "1311", "--json", "title"]})
    assert json.loads(r["stdout"]) == {"title": "other"}
    r = b.handle({"kind": "cli", "tool": "gh", "argv": ["pr", "view", "1311", "--json", "title", "-q", ".title"]})
    assert r["stdout"].strip() == "other"


def test_gh_api_numbers_and_canned_rate_limit(tmp_path):
    recs = [_gh_rec(["api", "repos/o/r/pulls/7/comments"], "[]")]
    b = _broker(tmp_path, recs)
    assert b.handle({"kind": "cli", "tool": "gh", "argv": ["api", "repos/o/r/pulls/8/comments"]})["rc"] == 1
    assert b.handle({"kind": "cli", "tool": "gh", "argv": ["api", "repos/o/r/pulls/7/comments"]})["rc"] == 0
    rl = b.handle({"kind": "cli", "tool": "gh", "argv": ["api", "rate_limit", "-q", ".rate.remaining"]})
    assert rl["rc"] == 0 and int(rl["stdout"]) > 0


def test_default_branch_refs_survive_when_nothing_was_pushed(tmp_path):
    import subprocess
    from tre.replay import environment as E
    r = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run(["git", "-C", str(r), "commit", "-q", "--allow-empty", "-m", "x"], check=True,
                   env={"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a",
                        "GIT_COMMITTER_EMAIL": "a@b", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})
    subprocess.run(["git", "-C", str(r), "branch", "-M", "main"], check=True)
    sha = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    env = {"branch": "main", "default_branch": "main", "identity": {"name": "", "email": ""}, "session_commits": [],
           "pushed_tip": None, "remote_url": "git@github.com:a/b.git", "default_tip": sha, "container_cwd": "/app",
           "placeholders": []}
    E.prepare_repo(r, env, tmp_path / "bare.git")
    assert (tmp_path / "bare.git/refs/heads/main").read_text().strip() == sha
    assert E.refs_for({**env, "branch": "feat", "pushed_tip": "abc"}) == [("main", sha), ("feat", "abc")]


def test_web_search_needs_a_close_match_and_never_replays_a_refusal(tmp_path):
    b = _broker(tmp_path, [
        _mcp_rec("replay_web", "WebSearch", {"query": "hand gesture recognition survey"},
                 "The user doesn't want to take this action right now. STOP"),
        _mcp_rec("replay_web", "WebSearch", {"query": "wheelchair control gesture recognition 2025"}, "wheelchair results")])
    ask = lambda q: b.mcp_call("replay_web", "WebSearch", {"query": q}, {})
    assert ask("hand gesture recognition survey")[1] == "miss"  # refused then: no result to give
    assert ask("multimodal gesture taxonomy")[1] == "miss"  # one shared word is not the same search
    r, src = ask("wheelchair control gesture recognition")
    assert src == "recorded" and r["content"][0]["text"] == "wheelchair results"
