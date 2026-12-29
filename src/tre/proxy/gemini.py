"""Anthropic Messages <-> Gemini generateContent (Gemini API key, or Vertex AI through gcloud credentials)."""

from __future__ import annotations

import base64
import json
import re
import subprocess
import time
import uuid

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

LEVEL = {"minimal": "LOW", "low": "LOW", "medium": "MEDIUM", "high": "HIGH", "xhigh": "XHIGH", "max": "XHIGH"}
# Google's documented placeholder for calls made by another model: a function call without a signature is a 400
FOREIGN = base64.b64encode(b"skip_thought_signature_validator").decode()
REFUSED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


class Gemini:
    name = "gemini"

    def __init__(self, model: str, api_key: str | None = None, project: str | None = None, location: str = "global",
                 base_url: str | None = None):
        self.model, self.key, self.project, self._tok = model, api_key, project, ("", 0.0)
        if project:
            host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
            self.base = f"{base_url or 'https://' + host}/v1/projects/{project}/locations/{location}/publishers/google"
        else:
            self.base = f"{base_url or 'https://generativelanguage.googleapis.com'}/v1beta"

    def url(self) -> str:
        return f"{self.base}/models/{self.model}:streamGenerateContent?alt=sse"

    def headers(self) -> dict:
        if not self.project:
            return {"x-goog-api-key": self.key}
        if time.time() > self._tok[1]:
            self._tok = (gcloud_token(), time.time() + 1500)
        return {"Authorization": f"Bearer {self._tok[0]}", "x-goog-user-project": self.project}

    def request(self, body: dict, replies: dict[str, list[dict]]) -> dict:
        contents, names = [], {}  # names: tool call id -> tool name, in call order
        for m in body["messages"]:
            for b in blocks(m["content"]):
                if b.get("type") == "tool_use":
                    names[b["id"]] = b["name"]
            if m["role"] == "assistant":
                parts = replies.get(reply_key(m["content"]) or "") or _assistant(m["content"])
                if parts and contents and contents[-1]["role"] == "model":  # calls must directly follow a user turn
                    contents[-1] = {"role": "model", "parts": contents[-1]["parts"] + parts}
                elif parts:
                    contents.append({"role": "model", "parts": parts})
            elif m["role"] == "system":  # Claude Code's mid-conversation reminders; Gemini has no such role
                if t := system_text(m["content"]):
                    t = f"<system-reminder>\n{t}\n</system-reminder>"
                    contents.append({"role": "user", "parts": [{"text": t}]})
            else:
                contents += _user(m["content"], names)
        if contents and contents[0]["role"] == "model":  # a call may not open the conversation
            contents.insert(0, {"role": "user", "parts": [{"text": "(start of the conversation)"}]})
        gen = {"thinkingConfig": {"thinkingLevel": LEVEL.get(effort(body), "HIGH")}}
        if body.get("max_tokens"):
            gen["maxOutputTokens"] = body["max_tokens"]
        out = {"contents": contents, "generationConfig": gen}
        if s := system_text(body.get("system")):
            out["systemInstruction"] = {"parts": [{"text": s}]}
        if ts := tools(body):
            out["tools"] = [{"functionDeclarations": [
                {"name": t["name"], "description": t.get("description", ""),
                 "parametersJsonSchema": {k: v for k, v in t["input_schema"].items() if k != "$schema"}} for t in ts]}]
            tc = body.get("tool_choice") or {}
            cfg = {"any": {"mode": "ANY"}, "none": {"mode": "NONE"},
                   "tool": {"mode": "ANY", "allowedFunctionNames": [tc.get("name")]}}.get(tc.get("type"))
            if cfg:
                out["toolConfig"] = {"functionCallingConfig": cfg}
        return out

    def error(self, status: int, text: str, retry_after: str | None) -> Upstream:
        try:
            d = json.loads(text)
            e = (d[0] if isinstance(d, list) else d)["error"]
        except (ValueError, KeyError, TypeError, IndexError):
            return http_error(status, text[:500], retry_after)
        return _error(status, e, retry_after)

    def collect(self, events) -> Reply:
        r, finish, u = Reply(), None, {}
        for e in events:
            if "error" in e:
                raise _error(int(e["error"].get("code") or 500), e["error"], None)
            if block := (e.get("promptFeedback") or {}).get("blockReason"):
                finish = "SAFETY"
                r.blocks.append({"type": "text", "text": f"[Gemini blocked the prompt: {block}]"})
            u = e.get("usageMetadata") or u
            for c in (e.get("candidates") or [])[:1]:
                finish = c.get("finishReason") or finish
                for p in (c.get("content") or {}).get("parts") or []:
                    _append(r.raw, p)
        if finish is None:
            raise Upstream(502, "api_error", "Gemini stream ended early", retry=True)
        for p in r.raw:
            if "functionCall" in p:
                f = p["functionCall"]
                f.setdefault("id", f"call_{uuid.uuid4().hex[:24]}")
                r.blocks.append({"type": "tool_use", "id": f["id"], "name": f["name"], "input": f.get("args") or {}})
            elif p.get("text") and not p.get("thought"):
                r.blocks.append({"type": "text", "text": p["text"]})
        calls = any(b["type"] == "tool_use" for b in r.blocks)
        if finish in REFUSED:
            r.stop_reason = "refusal"
        elif finish == "MAX_TOKENS":
            r.stop_reason = "max_tokens"
        elif finish != "STOP":  # MALFORMED_FUNCTION_CALL, UNEXPECTED_TOOL_CALL, OTHER, ...
            raise Upstream(502, "api_error", f"Gemini stopped with {finish}", retry=True)
        elif not r.blocks:
            raise Upstream(502, "api_error", "Gemini returned an empty reply", retry=True)
        elif calls:
            r.stop_reason = "tool_use"
        cached, thought = u.get("cachedContentTokenCount") or 0, u.get("thoughtsTokenCount") or 0
        prompt = (u.get("promptTokenCount") or 0) + (u.get("toolUsePromptTokenCount") or 0)
        r.usage = Usage(max(0, prompt - cached), cached, 0, (u.get("candidatesTokenCount") or 0) + thought, thought)
        return r


def gcloud_token() -> str:
    for sub in (["application-default"], []):
        try:
            r = subprocess.run(["gcloud", "auth", *sub, "print-access-token"], capture_output=True, text=True,
                               timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    raise Upstream(401, "authentication_error", "no Google credentials: run `gcloud auth application-default login`")


def _error(status: int, e: dict, retry_after: str | None) -> Upstream:
    msg = e.get("message") or json.dumps(e)[:500]
    if status == 400 and re.search(r"token count.*exceed|exceeds the maximum number of tokens", msg, re.I):
        return too_long(msg)
    if status == 400 and "API key not valid" in msg:
        status = 401
    for d in e.get("details") or []:  # RetryInfo: "17s"
        if (m := re.match(r"(\d+)", str(d.get("retryDelay") or ""))) and not retry_after:
            retry_after = m[1]
    return http_error(status, f"Gemini: {msg}", retry_after)


def _append(raw: list[dict], p: dict) -> None:
    """Join streamed text; signatures and function calls keep their own part, as they must be sent back unchanged."""
    last = raw[-1] if raw else None
    if last and set(p) <= {"text", "thought"} and set(last) <= {"text", "thought"} and \
            bool(p.get("thought")) == bool(last.get("thought")):
        last["text"] = last.get("text", "") + p.get("text", "")
    else:
        raw.append(dict(p))


def _part(b: dict) -> dict | None:
    if b.get("type") == "text":
        return {"text": b["text"]} if b.get("text") else None
    s = b.get("source") or {}
    if b.get("type") in ("image", "document") and s.get("type") == "base64":
        return {"inlineData": {"mimeType": s.get("media_type"), "data": s.get("data")}}
    if s.get("type") == "text":
        return {"text": s.get("data", "")}
    t = other_text(b)
    return {"text": t} if t else None


def _user(content, names: dict[str, str]) -> list[dict]:
    """Function responses first, in their own turn (it must directly follow the calls), then everything else."""
    outs, parts, order = [], [], {i: n for n, i in enumerate(names)}
    for b in blocks(content):
        if b.get("type") == "tool_result":
            ps = [p for x in blocks(b.get("content")) if (p := _part(x))]
            media = [p for p in ps if "inlineData" in p]
            text = "\n".join(p["text"] for p in ps if "text" in p) or ("(see the attached file)" if media else "")
            name = names.get(b["tool_use_id"], "unknown")
            outs.append({"functionResponse": {"id": b["tool_use_id"], "name": name,
                                              "response": {"error" if b.get("is_error") else "output": text}}})
            if media:
                parts += [{"text": f"Attached output of {name} ({b['tool_use_id']}):"}, *media]
        elif p := _part(b):
            parts.append(p)
    outs.sort(key=lambda p: order.get(p["functionResponse"]["id"], len(order)))  # results in the order of the calls
    return [{"role": "user", "parts": x} for x in (outs, parts) if x]


def _assistant(content) -> list[dict]:
    parts, signed = [], False
    for b in blocks(content):
        if b.get("type") == "text" and b.get("text"):
            parts.append({"text": b["text"]})
        elif b.get("type") == "tool_use":
            p = {"functionCall": {"id": b["id"], "name": b["name"], "args": b.get("input") or {}}}
            if not signed:  # only the first of parallel calls carries one
                p["thoughtSignature"], signed = FOREIGN, True
            parts.append(p)
    return parts
