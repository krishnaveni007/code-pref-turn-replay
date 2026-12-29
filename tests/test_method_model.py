"""Each model writes its own memory; Sonnet's existing caches keep their keys; outages never become memory."""

from __future__ import annotations

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from tre import actors, aux, cli
from tre.builders import base, ours_label, tellonce, transport
from tre.builders.mem0 import Mem0
from tre.judge import judge

GPT, GEMINI = actors.ACTORS["gpt-6.2-sol"], actors.ACTORS["gemini-4-hydrogen"]


@pytest.fixture(autouse=True)
def restore():
    yield
    aux.use_method_model(actors.ACTORS[actors.DEFAULT])


class _B:
    method, version = "m", "1"

    def __init__(self, writer=None):
        self.writer = writer

    def key(self, point, history):
        return "hk"  # like Mem0's: the builder's own key does not name the model

    def build(self, point, history, out):
        return {"aux_model": self.writer or aux.method_model()}


POINT = SimpleNamespace(user_id="u", point_id="p", statement_id="s", run_key="r")
HIST = SimpleNamespace(cutoff=SimpleNamespace(isoformat=lambda: "t"))


def test_each_model_has_its_own_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    dirs = {}
    for a in actors.ACTORS.values():
        aux.use_method_model(a)
        d, meta = base.build_cached(_B(), POINT, HIST)
        assert meta["cache"] == "miss" and meta["aux_model"] == a.model_id
        assert base.build_cached(_B(), POINT, HIST)[1]["cache"] == "hit"
        dirs[a.key] = (d, ours_label.cache_file("u"), ours_label._key(), tellonce.compiler_id())
    for col in zip(*dirs.values(), strict=True):
        assert len(set(col)) == len(actors.ACTORS)


def test_sonnet_keys_are_unchanged():
    import hashlib
    assert aux.method_model() == aux.AUX_MODEL == "claude-sonnet-5-5"
    assert base.cache_dir(_B(), POINT, HIST)[0].name == hashlib.sha256(b"m|1|u|hk").hexdigest()[:16]
    assert ours_label.cache_file("u") == ours_label.CACHE / "u.jsonl"
    assert tellonce.compiler_id() == "tre-claude-sonnet-5-5"


def test_memory_of_another_model_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "CACHE", tmp_path)
    aux.use_method_model(GEMINI)
    with pytest.raises(RuntimeError, match="written by claude-sonnet-5-5"):
        base.build_cached(_B("claude-sonnet-5-5"), POINT, HIST)
    assert not list(tmp_path.glob("m/*/meta.json"))


def test_methods_call_the_runs_model_and_the_judge_stays_on_sonnet(tmp_path, monkeypatch):
    monkeypatch.setattr(transport.config, "CACHE", tmp_path)
    aux.use_method_model(GPT)
    assert transport.CachedTransport("mem0").model == "gpt-6.2-sol"
    assert transport.CachedTransport("judge", model=judge.JUDGE_MODEL).model == "claude-sonnet-5-5"


def test_build_accepts_a_model(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "cmd_build", lambda a: seen.append((cli.ACTOR.key, aux.method_model())))
    for n in ("ACTOR", "JOBS", "LEDGER"):
        monkeypatch.setattr(cli, n, getattr(cli, n))
    cli.main(["build", "--model", GEMINI.key, "--condition", "mem0"])
    assert seen == [(GEMINI.key, "gemini-4-hydrogen")]


def _claude(monkeypatch, out: dict, seen: list):
    def run(cmd, **k):
        seen.append((cmd, k["env"]))
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")
    monkeypatch.setattr(aux.subprocess, "run", run)


OK = {"result": "hi", "total_cost_usd": 99, "modelUsage": {"x": {"inputTokens": 1_000_000 // 10, "outputTokens": 1000}}}


def test_gpt_call_goes_through_the_proxy_without_other_credentials(monkeypatch, tmp_path):
    monkeypatch.setattr(aux.config, "CACHE", tmp_path)
    monkeypatch.setattr(aux, "_proxies", {})
    monkeypatch.setenv("TRE_PROXY_UPSTREAM", "http://127.0.0.1:1")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "claude-token")
    seen: list = []
    _claude(monkeypatch, OK, seen)
    text, u = aux.call_text("p", model="gpt-6.2-sol")
    cmd, env = seen[0]
    assert cmd[cmd.index("--model") + 1] == "gpt-6.2-sol[1m]" and cmd[cmd.index("--effort") + 1] == aux.METHOD_EFFORT
    assert env["ANTHROPIC_BASE_URL"].startswith("http://127.0.0.1:") and "claude-token" not in env.values()
    assert text == "hi" and u.cost_usd == pytest.approx(0.21)  # listed price, not Claude Code's guess


def test_sonnet_call_is_unchanged(monkeypatch):
    seen: list = []
    _claude(monkeypatch, OK, seen)
    monkeypatch.setattr(aux.limit, "wait", lambda: None)
    aux.use_method_model(GPT)
    assert aux.call_text("p")[1].cost_usd == 99  # no model given: the judge / analysis model
    assert "--effort" not in seen[0][0] and seen[0][0][3] == "claude-sonnet-5-5"


@pytest.mark.parametrize("status,outage", [(401, True), (429, True), (503, True), (None, True), (400, False)])
def test_outage_is_told_apart_from_a_refused_prompt(monkeypatch, tmp_path, status, outage):
    monkeypatch.setattr(transport.config, "CACHE", tmp_path)
    monkeypatch.setattr(aux.limit, "wait", lambda: None)
    _claude(monkeypatch, {"is_error": True, "result": "no", "api_error_status": status}, [])
    t = transport.CachedTransport("x", retries=1)
    with pytest.raises(RuntimeError):
        t.call("p")
    if outage:
        with pytest.raises(aux.Unavailable):
            t.check()
    else:
        t.check()


def test_mem0_discards_memory_after_an_outage(monkeypatch, tmp_path):
    from datetime import UTC, datetime

    from tre.builders import mem0
    when = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(transport.config, "CACHE", tmp_path)
    monkeypatch.setattr(mem0, "LEARN", tmp_path / "learn")
    monkeypatch.setattr(mem0, "exchanges", lambda h: [("a", when, [{"role": "user", "content": "x"}])])

    def memory(store, t, tag):
        def add(*a, **k):  # Mem0 swallows the failed call itself
            t.unavailable = "429 quota"
        return SimpleNamespace(add=add, get_all=lambda **k: {"results": []})

    monkeypatch.setattr(mem0, "_memory", memory)
    monkeypatch.setattr(mem0, "dated_add", lambda w: __import__("contextlib").nullcontext())
    aux.use_method_model(GEMINI)
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(aux.Unavailable):
        Mem0().build(SimpleNamespace(user_id="u", run_key="r", turn_time=when), SimpleNamespace(turns=()), out)
    assert not list((tmp_path / "learn").glob("*")) and not (out / "store").exists()
    shutil.rmtree(out)
