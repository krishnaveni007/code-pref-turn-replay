"""Fake OpenAI Responses and Gemini endpoints that reject what the real ones document as invalid. Each conversation
gets one tool call (Bash) and then a text reply. Used by test_proxy.py and by hand for container runs:

  python tests/fake_upstreams.py PORT [DELAY_SECONDS]
"""

from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SECRET = "enc-REASONING-1"
SIG = "c2lnLTE="
CMD = "echo hi > proxy_probe.txt; cat proxy_probe.txt"


def check_openai(b: dict) -> str | None:
    if b.get("store") is not False or not b["model"].startswith("gpt-"):
        return "store/model"
    if b["reasoning"]["effort"] not in ("low", "medium", "high", "xhigh", "max"):
        return "effort"
    open_calls: dict[str, bool] = {}
    for n, it in enumerate(b["input"]):
        t = it.get("type")
        if t == "function_call":
            json.loads(it["arguments"])
            open_calls[it["call_id"]] = False
        elif t == "function_call_output":
            if open_calls.get(it["call_id"]) is not False:
                return f"input[{n}]: output without its call"
            open_calls[it["call_id"]] = True
            parts = it["output"] if isinstance(it["output"], list) else []
            if any(p["type"] not in ("input_text", "input_image", "input_file") for p in parts):
                return f"input[{n}]: bad output part"
        elif t == "message":
            if not it["content"] or it["role"] not in ("user", "assistant", "developer"):
                return f"input[{n}]: bad message"
            want = "output_" if it["role"] == "assistant" else "input_"
            if any(not c["type"].startswith(want) for c in it["content"]):
                return f"input[{n}]: bad content type for {it['role']}"
        elif t == "reasoning":
            if it.get("encrypted_content") != SECRET or b["input"][n + 1].get("call_id") != "call_live1":
                return f"input[{n}]: reasoning item changed or moved"
        else:
            return f"input[{n}]: unknown type {t}"
    if not all(open_calls.values()):
        return "a function call has no output"
    if "call_live1" in open_calls and not any(i.get("type") == "reasoning" for i in b["input"]):
        return "reasoning item was not passed back"
    return None


def check_gemini(b: dict) -> str | None:
    cs = b["contents"]
    if "thinkingBudget" in json.dumps(b.get("generationConfig")):
        return "thinking_budget"
    if cs[-1]["role"] != "user":
        return "last turn is not the user's"
    for n, c in enumerate(cs):
        if c["role"] not in ("user", "model") or not c["parts"]:
            return f"contents[{n}]: bad role or empty"
        calls = [p for p in c["parts"] if "functionCall" in p]
        if calls:
            if n == 0 or cs[n - 1]["role"] != "user":
                return f"contents[{n}]: function call turn must come after a user or function response turn"
            if not calls[0].get("thoughtSignature") or any("thoughtSignature" in p for p in calls[1:]):
                return f"contents[{n}]: function call is missing a thought_signature"
            if any(p["functionCall"]["id"] == "live1" and p.get("thoughtSignature") != SIG for p in calls):
                return f"contents[{n}]: live signature changed"
            after = cs[n + 1]["parts"] if n + 1 < len(cs) else []
            got = [p["functionResponse"] for p in after if "functionResponse" in p]
            made = [p["functionCall"] for p in calls]
            if [(g["id"], g["name"]) for g in got] != [(c["id"], c["name"]) for c in made]:
                want = [c["id"] for c in made]
                kind = "order" if sorted(g["id"] for g in got) == sorted(want) else "pairing"
                return f"contents[{n}]: function responses do not match the calls ({kind})"
        elif any("functionResponse" in p for p in c["parts"]):
            if n == 0 or not any("functionCall" in p for p in cs[n - 1]["parts"]):
                return f"contents[{n}]: response without a call"
    return None


def openai_events(b: dict):
    done = any(i.get("call_id") == "call_live1" for i in b["input"])
    tool = not done and any(t["name"] == "Bash" for t in b.get("tools", []))
    items = ([{"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": SECRET},
              {"type": "function_call", "id": "fc_1", "call_id": "call_live1", "name": "Bash", "status": "completed",
               "arguments": json.dumps({"command": CMD})}] if tool else
             [{"type": "message", "id": "msg_1", "role": "assistant", "status": "completed", "phase": "final_answer",
               "content": [{"type": "output_text", "text": "done"}]}])
    yield {"type": "response.created", "response": {}}
    for i, it in enumerate(items):
        yield {"type": "response.output_item.done", "output_index": i, "item": it}
    yield {"type": "response.completed", "response": {"status": "completed", "usage": {
        "input_tokens": 300_000, "input_tokens_details": {"cached_tokens": 100_000, "cache_write_tokens": 50_000},
        "output_tokens": 1000, "output_tokens_details": {"reasoning_tokens": 400}}}}


def gemini_events(b: dict):
    done = any("live1" == (p.get("functionCall") or {}).get("id") for c in b["contents"] for p in c["parts"])
    names = [f["name"] for t in b.get("tools", []) for f in t["functionDeclarations"]]
    if not done and "Bash" in names:
        yield {"candidates": [{"content": {"role": "model", "parts": [{"text": "Checking"}]}}]}
        yield {"candidates": [{"content": {"role": "model", "parts": [{"text": " now."}, {
            "functionCall": {"id": "live1", "name": "Bash", "args": {"command": CMD}}, "thoughtSignature": SIG}]}}]}
    else:
        yield {"candidates": [{"content": {"role": "model", "parts": [{"text": "done"}]}}]}
    yield {"candidates": [{"content": {"role": "model", "parts": [{"text": "", "thoughtSignature": "ZmluYWw="}]},
                           "finishReason": "STOP"}],
           "usageMetadata": {"promptTokenCount": 300_000, "cachedContentTokenCount": 100_000,
                             "candidatesTokenCount": 600, "thoughtsTokenCount": 400}}


def server(port: int = 0, delay: float = 0, seen: list | None = None,
           script: list | None = None) -> ThreadingHTTPServer:
    """`script`: responses to give first, as (status, body, headers); then normal behaviour. `seen`: request log."""

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            gem = "generateContent" in self.path or "streamGenerateContent" in self.path
            if seen is not None:
                seen.append(b)
            bad = check_gemini(b) if gem else check_openai(b)
            status, body, headers = script.pop(0) if script else (200, None, {})
            if status == 200 and bad:
                print("REJECTED", bad, flush=True)
                status, body = 400, {"error": {"message": bad, "code": 400 if gem else "invalid_value"}}
            time.sleep(delay)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            if body is not None:
                self.wfile.write((body if isinstance(body, str) else json.dumps(body)).encode())
                return
            for e in (gemini_events if gem else openai_events)(b):
                self.wfile.write(f"data: {json.dumps(e)}\r\n\r\n".encode())

    return ThreadingHTTPServer(("127.0.0.1", port), H)


if __name__ == "__main__":
    server(int(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 0).serve_forever()
