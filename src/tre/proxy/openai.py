"""Anthropic Messages <-> OpenAI Responses API (stateless: store=false, encrypted reasoning passed back verbatim)."""

from __future__ import annotations

import json

from tre.proxy.common import (
    Reply,
    Upstream,
    Usage,
    blocks,
    effort,
    http_error,
    other_text,
    reply_key,
    system_text,
    too_long,
    tools,
)

EFFORT = {"minimal": "low"}  # not accepted by GPT-6.x; the other levels have the same names


class OpenAI:
    name = "openai"

    def __init__(self, model: str, api_key: str, base_url: str = "https://api.openai.com/v1", cache_key: str = "tre"):
        self.model, self.key, self.base, self.cache_key = model, api_key, base_url.rstrip("/"), cache_key

    def url(self) -> str:
        return f"{self.base}/responses"

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"}

    def request(self, body: dict, replies: dict[str, list[dict]]) -> dict:
        items: list[dict] = []
        for m in body["messages"]:
            if m["role"] == "assistant":
                items += replies.get(reply_key(m["content"]) or "") or _assistant(m["content"])
            elif m["role"] == "system":  # Claude Code's mid-conversation reminders
                if t := system_text(m["content"]):
                    items.append({"type": "message", "role": "developer", "content": [_text(t)]})
            else:
                items += _user(m["content"])
        out = {"model": self.model, "input": items, "stream": True, "store": False,
               "include": ["reasoning.encrypted_content"], "prompt_cache_key": self.cache_key,
               "reasoning": {"effort": EFFORT.get(effort(body), effort(body))}}
        if s := system_text(body.get("system")):
            out["instructions"] = s
        if body.get("max_tokens"):
            out["max_output_tokens"] = max(16, body["max_tokens"])
        if ts := tools(body):
            out["tools"] = [{"type": "function", "name": t["name"], "description": t.get("description", ""),
                             "parameters": t["input_schema"], "strict": False} for t in ts]
            tc = body.get("tool_choice") or {}
            choice = {"any": "required", "none": "none", "tool": {"type": "function", "name": tc.get("name")}}
            out["tool_choice"] = choice.get(tc.get("type"), "auto")
            if tc.get("disable_parallel_tool_use"):
                out["parallel_tool_calls"] = False
        return out

    def error(self, status: int, text: str, retry_after: str | None) -> Upstream:
        try:
            e = json.loads(text)["error"]
        except (ValueError, KeyError, TypeError):
            return http_error(status, text[:500], retry_after)
        return _error(status, e, retry_after)

    def collect(self, events) -> Reply:
        r, final = Reply(), None
        for e in events:
            t = e.get("type")
            if t == "response.output_item.done":
                r.raw.append({k: v for k, v in e["item"].items() if k not in ("id", "status")})  # ids are not stored
            elif t in ("response.completed", "response.incomplete"):
                final = e["response"]
            elif t == "response.failed":
                raise _error(500, e["response"].get("error") or {}, None)
            elif t == "error":
                raise _error(500, e.get("error") or e, None)
        if final is None:
            raise Upstream(502, "api_error", "OpenAI stream ended early", retry=True)
        for it in r.raw:
            if it["type"] == "message":
                text = "".join(c.get("text") or c.get("refusal") or "" for c in it["content"])
                if text:
                    r.blocks.append({"type": "text", "text": text})
                if any(c.get("type") == "refusal" for c in it["content"]):
                    r.stop_reason = "refusal"
            elif it["type"] == "function_call":
                try:
                    args = json.loads(it["arguments"] or "{}")
                except ValueError:  # cut off by max_output_tokens
                    if final.get("status") == "incomplete":
                        continue
                    raise Upstream(502, "api_error", "OpenAI returned malformed tool arguments", retry=True) from None
                r.blocks.append({"type": "tool_use", "id": it["call_id"], "name": it["name"], "input": args})
        reason = (final.get("incomplete_details") or {}).get("reason")
        if reason == "content_filter":
            r.stop_reason = "refusal"
        elif final.get("status") == "incomplete":
            r.stop_reason = "max_tokens"
        elif any(b["type"] == "tool_use" for b in r.blocks):
            r.stop_reason = "tool_use"
        u = final.get("usage") or {}
        d = u.get("input_tokens_details") or {}
        reasoning = (u.get("output_tokens_details") or {}).get("reasoning_tokens") or 0
        cached, written = d.get("cached_tokens") or 0, d.get("cache_write_tokens") or 0
        r.usage = Usage(max(0, (u.get("input_tokens") or 0) - cached - written), cached, written,
                        u.get("output_tokens") or 0, reasoning)
        return r


def _error(status: int, e: dict, retry_after: str | None) -> Upstream:
    code, msg = e.get("code") or "", e.get("message") or json.dumps(e)[:500]
    if code == "context_length_exceeded":
        return too_long(msg)
    if code == "insufficient_quota":  # a 429 that waiting does not fix
        return Upstream(403, "permission_error", f"OpenAI: {msg}")
    if code == "rate_limit_exceeded":
        return Upstream(429, "rate_limit_error", msg, retry_after=retry_after)
    if status == 500 and e.get("type") == "invalid_request_error":
        status = 400
    return http_error(status, f"OpenAI: {msg}", retry_after)


def _text(t: str) -> dict:
    return {"type": "input_text", "text": t}


def _part(b: dict) -> dict | None:
    if b.get("type") == "text":
        return _text(b["text"]) if b.get("text") else None
    s = b.get("source") or {}
    if b.get("type") in ("image", "document") and s.get("type") in ("base64", "url"):
        data = s.get("url") or f"data:{s.get('media_type')};base64,{s.get('data')}"
        if b["type"] == "image":
            return {"type": "input_image", "image_url": data, "detail": "auto"}
        return {"type": "input_file", **({"file_url": data} if s["type"] == "url" else
                                         {"filename": b.get("title") or "document.pdf", "file_data": data})}
    if s.get("type") == "text":
        return _text(s.get("data", ""))
    t = other_text(b)
    return _text(t) if t else None


def _user(content) -> list[dict]:
    outs, parts = [], []
    for b in blocks(content):
        if b.get("type") == "tool_result":
            c = b.get("content")
            out = c if isinstance(c, str) else [p for x in blocks(c) if (p := _part(x))]
            outs.append({"type": "function_call_output", "call_id": b["tool_use_id"], "output": out or ""})
        elif p := _part(b):
            parts.append(p)
    return outs + ([{"type": "message", "role": "user", "content": parts}] if parts else [])


def _assistant(content) -> list[dict]:
    """Restored history (another model's words). `phase` tells the model which texts were notes before tool calls."""
    bs = blocks(content)
    phase = "commentary" if any(b.get("type") == "tool_use" for b in bs) else "final_answer"
    items = []
    for b in bs:
        if b.get("type") == "text" and b.get("text"):
            items.append({"type": "message", "role": "assistant", "phase": phase,
                          "content": [{"type": "output_text", "text": b["text"]}]})
        elif b.get("type") == "tool_use":
            items.append({"type": "function_call", "call_id": b["id"], "name": b["name"],
                          "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)})
    return items
