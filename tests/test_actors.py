"""Actor models: routing, separate storage per model, and prices."""

from __future__ import annotations

import os
import subprocess

import pytest

from tre import actors, cli, config, ledger
from tre.proxy.common import Usage

GPT = actors.ACTORS["gpt-6.2-sol"]


@pytest.fixture
def restore_cli():
    old = cli.ACTOR, cli.JOBS, cli.LEDGER
    yield
    cli.ACTOR, cli.JOBS, cli.LEDGER = old


def test_default_model_keeps_paths_and_others_are_separate(restore_cli):
    jobs, led = cli.JOBS, cli.LEDGER
    cli.use_actor(actors.DEFAULT)
    assert (cli.JOBS, cli.LEDGER) == (jobs, led)
    cli.use_actor("gpt-6.2-sol")
    assert cli.JOBS == jobs.with_name(jobs.name + "_gpt-6.2-sol")
    assert cli.LEDGER == led.with_name(led.stem + ".gpt-6.2-sol.sqlite")


def test_every_actor_asks_for_the_1m_window():
    assert all(a.harbor_model.endswith("[1m]") for a in actors.ACTORS.values())


@pytest.mark.parametrize("key", [k for k, a in actors.ACTORS.items() if a.route != "anthropic"])
def test_container_gets_only_the_proxy_token(key, monkeypatch, tmp_path):
    from tre.harbor_agent import ReplayClaudeCode
    from tre.proxy.server import BLANK_VARS, KEY_VARS, URL_VARS

    monkeypatch.delenv("CLAUDE_FORCE_OAUTH", raising=False)
    for k in KEY_VARS:
        monkeypatch.setenv(k, "proxy-token")
    for k in URL_VARS:
        monkeypatch.setenv(k, "http://host.docker.internal:1")
    for k in BLANK_VARS:
        monkeypatch.setenv(k, "")
    make = lambda: ReplayClaudeCode(tmp_path, model_name=actors.ACTORS[key].harbor_model)  # noqa: E731
    monkeypatch.delenv("TRE_PROXY_LOG", raising=False)
    with pytest.raises(RuntimeError, match="needs the proxy"):
        make()._resolve_auth_env()
    monkeypatch.setenv("TRE_PROXY_LOG", "x")
    a = make()
    env = a._resolve_auth_env()
    assert env["ANTHROPIC_AUTH_TOKEN"] == "proxy-token" and env["ANTHROPIC_BASE_URL"] == "http://host.docker.internal:1"
    assert not env["CLAUDE_CODE_OAUTH_TOKEN"] and not env["ANTHROPIC_API_KEY"]
    assert a.model_connection.inference_base_url == "http://host.docker.internal:1"  # what Harbor allowlists
    model = a._resolved_model_name()
    assert set(a._model_alias_env(model, all_aliases=True).values()) == {model}  # subagents use the same model
    for k in KEY_VARS[1:]:  # a real provider key (Harbor reads .env itself) must stop the trial
        monkeypatch.setenv(k, "real-key")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "proxy-token")
    b = make()
    if "real-key" in b.model_connection.env.values():
        with pytest.raises(RuntimeError, match="another credential"):
            b._resolve_auth_env()


def _run_harbor(tmp_path, model, env):
    """run_harbor.sh from a scratch repo, with a stub `uv` that prints what it got."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "run_harbor.sh").write_text((config.REPO / "scripts" / "run_harbor.sh").read_text())
    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin" / "uv"
    uv.write_text('#!/bin/bash\necho "ARGS $*"\nenv | grep -E "^(CLAUDE|ANTHROPIC)" | sort\n')
    uv.chmod(0o755)
    base = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    if model:
        base["TRE_ACTOR_MODEL"] = model
    return subprocess.run(["bash", str(tmp_path / "scripts" / "run_harbor.sh"), "T", "none"], capture_output=True,
                          text=True, env=base | env)


def test_run_harbor_wraps_other_models_in_the_proxy(tmp_path):
    r = _run_harbor(tmp_path, GPT.harbor_model, {"CLAUDE_CODE_OAUTH_TOKEN": "oat", "ANTHROPIC_BASE_URL": "http://x"})
    assert f"run python -m tre.proxy.server {GPT.harbor_model} -- harbor run" in r.stdout
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in r.stdout and "ANTHROPIC_BASE_URL" not in r.stdout


def test_run_harbor_default_is_sonnet(tmp_path):
    r = _run_harbor(tmp_path, None, {"CLAUDE_CODE_OAUTH_TOKEN": "oat"})
    assert "-m anthropic/claude-sonnet-5-5[1m] " in r.stdout and "CLAUDE_FORCE_OAUTH=1" in r.stdout


def test_run_harbor_missing_token_is_named(tmp_path):
    r = _run_harbor(tmp_path, None, {})
    assert r.returncode == 2 and "CLAUDE_CODE_OAUTH_TOKEN not set" in r.stderr


def test_price_per_request():
    u = Usage(input=100_000, cache_read=100_000, cache_write=10_000, output=1000)
    assert GPT.price.cost(u) == pytest.approx(0.2 + 0.01 + 0.025 + 0.01)
    u.input = 200_000  # over 272k in total: the whole request is billed at the long rate
    assert GPT.price.cost(u) == pytest.approx(2 * (0.4 + 0.01 + 0.025) + 1.5 * 0.01)


def test_env_file_key_wins_over_the_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "old-shell-key")
    monkeypatch.setattr(config, "_dotenv", lambda *a: {"GEMINI_API_KEY": "from-env-file"})
    assert config.provider_secret("GEMINI_API_KEY") == "from-env-file"


def test_merge_refuses_different_models(tmp_path):
    for name, model in (("a", "m1"), ("b", "m2")):
        con = ledger.connect(tmp_path / f"{name}.sqlite")
        con.execute("INSERT INTO rows (trial_id, metric, actor_model, status) VALUES (?, 'adheres', ?, 'ok')",
                    (name, model))
        con.commit()
    with pytest.raises(SystemExit, match="different actor models"):
        ledger.merge([tmp_path / "a.sqlite", tmp_path / "b.sqlite"], tmp_path / "m.sqlite")
