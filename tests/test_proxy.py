"""The translation proxy against fake providers that enforce the documented request rules (fake_upstreams.py)."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import fake_upstreams as fake  # noqa: E402

from tre import actors  # noqa: E402
from tre.proxy import server  # noqa: E402
from tre.proxy.gemini import FOREIGN, Gemini  # noqa: E402
from tre.proxy.openai import OpenAI  # noqa: E402

BASH = {"name": "Bash", "description": "run", "input_schema": {
    "$schema": "x", "type": "object", "properties": {"command": {"type": "string"}}}}
IMG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA=="}}


def _call(i, name="Bash"):
    return {"type": "tool_use", "id": i, "name": name, "input": {"command": i}}


def _res(i, content="ok", **k):
    return {"type": "tool_result", "tool_use_id": i, "content": content, **k}


HISTORY = [  # another model's session, with the shapes found in the 85 restored ones
    {"role": "user", "content": "hello"},
    {"role": "assistant", "content": [{"type": "thinking", "thinking": "t", "signature": "s"},
                                      {"type": "text", "text": "Looking."}]},
    {"role": "assistant", "content": [_call("toolu_a"), _call("toolu_b", "Read")]},
    {"role": "user", "content": [_res("toolu_b", [{"type": "text", "text": "shot"}, IMG]),
                                 _res("toolu_a", "boom", is_error=True), {"type": "text", "text": "and this"}]},
    {"role": "system", "content": "a reminder"},
    {"role": "assistant", "content": [{"type": "text", "text": "Finished."}]},
    {"role": "user", "content": [{"type": "tool_reference", "tool_name": "X"}, {"type": "text", "text": "next"}]},
]
BODY = {"model": "m[1m]", "max_tokens": 32000, "system": [{"type": "text", "text": "SYS"}], "messages": HISTORY,
        "tools": [BASH], "thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}


def test_openai_request():
    r = OpenAI("gpt-6.2-sol", "k").request(BODY, {})
    assert fake.check_openai(r) is None
    assert r["instructions"] == "SYS" and r["reasoning"] == {"effort": "high"} and r["store"] is False
    phases = {i["content"][0]["text"]: i["phase"] for i in r["input"] if i.get("role") == "assistant"}
    assert phases["Finished."] == "final_answer"
    assert [i["role"] for i in r["input"] if i["type"] == "message"].count("developer") == 1
    out = {i["call_id"]: i["output"] for i in r["input"] if i["type"] == "function_call_output"}
    assert out["toolu_b"][1]["image_url"] == "data:image/png;base64,AA==" and out["toolu_a"] == "boom"


def test_openai_text_before_calls_is_commentary():
    m = [HISTORY[0], {"role": "assistant", "content": [{"type": "text", "text": "Now"}, _call("t1")]},
         {"role": "user", "content": [_res("t1")]}]
    r = OpenAI("gpt-6.2-sol", "k").request({**BODY, "messages": m}, {})
    assert r["input"][1]["phase"] == "commentary"


def test_gemini_request():
    r = Gemini("gemini-4-hydrogen", "k").request(BODY, {})
    assert fake.check_gemini(r) is None
    assert [c["role"] for c in r["contents"][:4]] == ["user", "model", "user", "user"]  # assistant turns merged
    calls = [p for p in r["contents"][1]["parts"] if "functionCall" in p]
    assert calls[0]["thoughtSignature"] == FOREIGN and "thoughtSignature" not in calls[1]
    res = [p["functionResponse"] for p in r["contents"][2]["parts"]]
    assert [x["id"] for x in res] == ["toolu_a", "toolu_b"] and res[0]["response"] == {"error": "boom"}
    assert any("inlineData" in p for p in r["contents"][3]["parts"])
    assert r["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "HIGH"}
    assert "$schema" not in r["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"]


def test_gemini_history_opening_with_a_call():
    m = [{"role": "assistant", "content": [_call("t1")]}, {"role": "user", "content": [_res("t1")]}]
    assert fake.check_gemini(Gemini("g", "k").request({**BODY, "messages": m}, {})) is None


@pytest.fixture(params=["openai", "gemini"])
def rig(request, tmp_path):
    """(post, upstream requests, scripted upstream responses, log rows)"""
    seen, script = [], []
    up = fake.server(seen=seen, script=script)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{up.server_port}"
    key = {"openai": "gpt-6.2-sol", "gemini": "gemini-4-hydrogen"}[request.param]
    t = OpenAI(key, "k", base) if request.param == "openai" else Gemini(key, "k", base_url=base)
    log = tmp_path / "log.jsonl"
    with server.serve(t, actors.ACTORS[key].price, log) as (url, token):
        def post(messages, tok=token, **k):
            return httpx.post(f"{url}/v1/messages?beta=true", json={**BODY, "messages": messages, **k},
                              headers={"authorization": f"Bearer {tok}"}, timeout=60)
        yield post, seen, script, lambda: [json.loads(x) for x in log.read_text().splitlines()]
    up.shutdown()


def test_tool_loop_passes_reasoning_back(rig):
    post, seen, _, rows = rig
    a = post(HISTORY).json()
    call = a["content"][-1]
    assert a["stop_reason"] == "tool_use" and call["input"] == {"command": fake.CMD}
    b = post([*HISTORY, {"role": "assistant", "content": a["content"]},
              {"role": "user", "content": [_res(call["id"])]}]).json()  # the fake rejects lost or changed signatures
    assert b["content"] == [{"type": "text", "text": "done"}] and b["stop_reason"] == "end_turn"
    assert len(seen) == 2 and all(r["status"] == 200 and r["cost_usd"] > 0 for r in rows())
    u = a["usage"]
    assert u["input_tokens"] + u["cache_read_input_tokens"] + u["cache_creation_input_tokens"] == 300_000


def test_stream_events(rig):
    post, *_ = rig
    ev = [json.loads(x[6:]) for x in post(HISTORY, stream=True).text.splitlines() if x.startswith("data: ")]
    assert ev[0]["type"] == "message_start" and ev[-1]["type"] == "message_stop"
    args = [e["delta"]["partial_json"] for e in ev if (e.get("delta") or {}).get("type") == "input_json_delta"]
    assert json.loads(args[0]) == {"command": fake.CMD}


def test_errors(rig, monkeypatch):
    post, seen, script, _ = rig
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    assert post(HISTORY, tok="wrong").status_code == 401 and not seen
    script.append((503, {"error": {"message": "busy", "code": 503}}, {}))
    assert post(HISTORY).status_code == 200 and len(seen) == 2  # retried by the proxy
    script.append((429, {"error": {"message": "slow down", "code": 429}}, {"retry-after": "7"}))
    r = post(HISTORY)
    assert r.status_code == 429 and r.headers["retry-after"] == "7"  # Claude Code waits and retries
    script.append((400, {"error": {"code": "context_length_exceeded", "message":
                                   "The input token count (2) exceeds the maximum number of tokens allowed (1)."}}, {}))
    assert post(HISTORY).json()["error"]["message"].startswith("prompt is too long")  # makes Claude Code compact


def test_wrapped_command_sees_no_provider_settings(monkeypatch, tmp_path):
    """Harbor forwards these to the container; the trial's credential check would stop the run."""
    for k in (*server.KEY_VARS, *server.URL_VARS, *server.BLANK_VARS):
        monkeypatch.setenv(k, "real")
    monkeypatch.setenv("TRE_PROXY_UPSTREAM", "http://127.0.0.1:1")
    monkeypatch.setattr(server, "container_route", lambda: ("127.0.0.1", "127.0.0.1"))  # no Docker needed
    out = tmp_path / "env.json"
    code = f"import json, os; json.dump(dict(os.environ), open({str(out)!r}, 'w'))"
    assert server.main(["gemini-4-hydrogen", "--", sys.executable, "-c", code]) == 0
    env = json.loads(out.read_text())
    assert "real" not in env.values() and all(env[k] == "" for k in server.BLANK_VARS)


def test_upstream_connections_probe_for_a_dropped_network(rig, monkeypatch):
    made = []
    real = server.httpx.HTTPTransport
    monkeypatch.setattr(server.httpx, "HTTPTransport", lambda **k: made.append(k) or real(**k))
    server.Proxy(None, None, None)
    opts = {(a, b): v for a, b, v in made[0]["socket_options"]}
    assert opts[server.socket.SOL_SOCKET, server.socket.SO_KEEPALIVE] == 1
    post, *_ = rig
    assert post(HISTORY).status_code == 200  # the options are valid on this platform


def test_dropped_connection_is_retried(rig, monkeypatch):
    post, seen, _, rows = rig
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    real, n = server.Proxy._once, []

    def once(self, payload):
        n.append(1)
        if len(n) == 1:
            raise httpx.ReadError("[Errno 60] Operation timed out")
        return real(self, payload)

    monkeypatch.setattr(server.Proxy, "_once", once)
    assert post(HISTORY).status_code == 200 and [r["status"] for r in rows()] == [502, 200]


@pytest.mark.parametrize("platform,engine,want", [
    ("darwin", "Docker Desktop", ("host.docker.internal", "127.0.0.1")),
    ("linux", "Docker Desktop", ("host.docker.internal", "127.0.0.1")),
    ("linux", "Ubuntu 24.04.1 LTS", ("172.17.0.1", "172.17.0.1"))])
def test_container_route(monkeypatch, platform, engine, want):
    for k in ("TRE_PROXY_HOST", "TRE_PROXY_BIND"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(server.sys, "platform", platform)
    monkeypatch.setattr(server, "_docker", lambda cmd, *a: engine if cmd == "info" else "fd00::1 172.17.0.1")
    assert server.container_route() == want
    monkeypatch.setenv("TRE_PROXY_BIND", "10.0.0.5")
    assert server.container_route() == ("10.0.0.5", "10.0.0.5")


def test_unusable_bind_address_is_explained(tmp_path):
    with pytest.raises(SystemExit, match="TRE_PROXY_BIND"):
        with server.serve(None, None, tmp_path / "l", bind="203.0.113.1"):
            pass
