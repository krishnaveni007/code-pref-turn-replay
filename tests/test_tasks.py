"""Phase 3 pieces that need no containers: settings merge, dependency detection, trajectory parsing helpers."""

from __future__ import annotations

import json

from tre.conditions import Artifacts, log_hook_settings, merge_settings
from tre.harbor_agent import _files_read, _stream_cost
from tre.tasks import deps


def test_condition_hooks_are_added_next_to_the_logging_hook():
    extra = {"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "x"}]}]}, "model": "m"}
    s = merge_settings(log_hook_settings(), extra)
    assert len(s["hooks"]["UserPromptSubmit"]) == 2 and s["model"] == "m"
    assert set(s["hooks"]) >= {"SessionStart", "Stop", "SubagentStop"}


def test_none_needs_no_artifacts(tmp_path):
    a = Artifacts.load("none", None)
    assert a.memory is None and a.settings() == {} and a.meta() == {"method": "none"}
    (tmp_path / "memory").mkdir()
    b = Artifacts.load("ours", tmp_path)
    assert b.memory == tmp_path / "memory" and b.skills is None


def test_deps_per_lockfile_dir_and_pnpm_workspace(tmp_path):
    repo = tmp_path / "repo"
    for f in ("apps/web/package.json", "apps/web/pnpm-lock.yaml", "tools/py/uv.lock", "node_modules/x/package.json"):
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text("{}")
    files, cmd = deps(repo, tmp_path / "deps")
    assert "node_modules/x/package.json" not in files
    assert "cd /app/apps/web && (pnpm install --frozen-lockfile" in cmd and "cd /app/tools/py && uv sync" in cmd
    ws = tmp_path / "ws"
    for f in ("package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "packages/a/package.json"):
        (ws / f).parent.mkdir(parents=True, exist_ok=True)
        (ws / f).write_text("{}")
    _, cmd = deps(ws, tmp_path / "deps2")
    assert cmd.count("pnpm install --frozen-lockfile") == 1 and "cd /app &&" in cmd


def test_files_read_and_stream_cost(tmp_path):
    s = tmp_path / "sessions" / "projects" / "-app"
    s.mkdir(parents=True)
    mem = "/logs/agent/sessions/projects/-app/memory/a.md"
    use = [{"type": "tool_use", "name": "Read", "input": {"file_path": mem}},
           {"type": "tool_use", "name": "Skill", "input": {"skill": "pr"}},
           {"type": "tool_use", "name": "Read", "input": {"file_path": "/app/CLAUDE.md"}},
           {"type": "tool_use", "name": "Bash", "input": {"command": "ls; cat /x/memory/b.md"}}]
    (s / "x.jsonl").write_text(json.dumps({"type": "assistant", "message": {"content": use}}) + "\n")
    r = _files_read(tmp_path)
    assert r == {"memory": [mem, "/x/memory/b.md"], "skills": ["pr"],
                 "claude_md": ["/app/CLAUDE.md"]}
    (tmp_path / "cc.txt").write_text('{"type":"system"}\n{"type":"result","total_cost_usd":1.25}\n')
    assert _stream_cost(tmp_path / "cc.txt") == 1.25
