import asyncio
import json
import subprocess
import sys

import pytest
from harbor.agents.installed.base import NonZeroAgentExitCodeError
from harbor.agents.installed.claude_code import ClaudeCode

from tre import spend_cap


def _row(usd):
    return json.dumps({"status": 200, "cost_usd": usd}) + "\n"


def test_spent_ignores_errors_and_partial_rows(tmp_path):
    f = tmp_path / "u.jsonl"
    assert spend_cap.spent(f) == 0
    f.write_text(_row(1.5) + json.dumps({"status": 503}) + "\n" + _row(2) + '{"status": 20')
    assert spend_cap.spent(f) == 3.5


def test_limit_default_and_override(monkeypatch):
    monkeypatch.delenv("TRE_MAX_TURN_USD", raising=False)
    assert spend_cap.limit_usd() == 15
    monkeypatch.setenv("TRE_MAX_TURN_USD", "0")
    assert spend_cap.limit_usd() == 0


@pytest.mark.parametrize("usd,capped", [(14.9, False), (15.1, True)])
@pytest.mark.parametrize("fails", [False, True])
def test_run_ends_at_the_limit_and_keeps_the_trial(tmp_path, monkeypatch, usd, capped, fails):
    """Over the limit: interrupted, marked, final diff still taken, no error even if claude exits non-zero.
    Under it: untouched, and a real failure is still an error."""
    from tre.harbor_agent import ReplayClaudeCode
    log, logs, sent, ran = tmp_path / "u.jsonl", tmp_path / "logs", [], []
    logs.mkdir()
    log.write_text(_row(usd))
    monkeypatch.setenv("TRE_PROXY_LOG", str(log))
    monkeypatch.delenv("TRE_MAX_TURN_USD", raising=False)
    agent = ReplayClaudeCode(logs, model_name="gemini/gemini-4-hydrogen[1m]")

    async def root(env, command, **k):
        sent.append(command)

    async def user(env, command, **k):
        ran.append(command)

    async def claude(self, *a):
        for _ in range(20):
            await asyncio.sleep(0.01)
            if sent:
                break
        if fails:
            raise NonZeroAgentExitCodeError("exit 130")

    monkeypatch.setattr(agent, "exec_as_root", root)
    monkeypatch.setattr(agent, "exec_as_agent", user)
    monkeypatch.setattr(ClaudeCode, "run", claude)
    if fails and not capped:
        with pytest.raises(NonZeroAgentExitCodeError):
            asyncio.run(agent.run("x", None, None))
    else:
        asyncio.run(agent.run("x", None, None))
    assert bool(sent) == capped == (logs / "capped.json").exists()
    assert all("-INT" in c for c in sent)
    assert "turn_diff.patch" in ran[-1] and (logs / "proxy_usage.jsonl").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="needs /proc")
def test_signal_command_syntax():
    assert subprocess.run(["sh", "-n", "-c", spend_cap.signal_command("INT")]).returncode == 0
