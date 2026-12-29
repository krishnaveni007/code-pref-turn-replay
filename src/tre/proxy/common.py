"""Shared by the translators. A translator has request(body) -> payload, url/headers(), and collect(events) -> Reply."""

from __future__ import annotations

import json
from dataclasses import dataclass, field


class Upstream(Exception):
    """An upstream failure as an Anthropic error. `retry`: safe for the proxy itself to try again."""

    def __init__(self, status: int, kind: str, message: str, retry: bool = False, retry_after: str | None = None):
        super().__init__(message)
        self.status, self.kind, self.message, self.retry, self.retry_after = status, kind, message, retry, retry_after


@dataclass
class Usage:
    input: int = 0  # uncached, not written to the cache
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0  # reasoning included
    reasoning: int = 0


@dataclass
class Reply:
    blocks: list[dict] = field(default_factory=list)  # Anthropic text / tool_use blocks
    stop_reason: str = "end_turn"
    usage: Usage = field(default_factory=Usage)
    raw: list[dict] = field(default_factory=list)  # provider-native items, replayed verbatim later in the turn


def blocks(content) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return [b for b in content or [] if isinstance(b, dict)]


def system_text(system) -> str:
    return "\n\n".join(b["text"] for b in blocks(system) if b.get("type") == "text" and b.get("text"))


def tools(body: dict) -> list[dict]:
    """Client tools (Anthropic server tools have no schema and cannot be served elsewhere)."""
    return [t for t in body.get("tools") or [] if t.get("input_schema") is not None]


def effort(body: dict) -> str:
    """Claude Code's effort level; calls with thinking off (titles, summaries) get the lowest level."""
    if (body.get("thinking") or {}).get("type", "disabled") == "disabled":
        return "low"
    return (body.get("output_config") or {}).get("effort") or "high"


def reply_key(content) -> str | None:
    """Identifies an assistant message across requests: its tool call ids, else its text."""
    bs = blocks(content)
    ids = [b["id"] for b in bs if b.get("type") == "tool_use"]
    if ids:
        return "ids:" + ",".join(ids)
    text = "".join(b.get("text", "") for b in bs if b.get("type") == "text").strip()
    return "text:" + text if text else None


def other_text(b: dict) -> str | None:
    """Blocks with no equivalent elsewhere, as text; None = drop (old reasoning, markers)."""
    if b.get("type") == "tool_reference":
        return f"[tool loaded: {b.get('tool_name')}]"
    if b.get("type") in ("thinking", "redacted_thinking", "fallback"):
        return None
    return f"[{b.get('type')} block omitted]"


def sse(lines):
    """JSON payloads of a server-sent event stream."""
    for line in lines:
        if line.startswith("data:") and (d := line[5:].strip()) and d != "[DONE]":
            yield json.loads(d)


def too_long(message: str) -> Upstream:
    # Claude Code recognises this wording and compacts the conversation
    return Upstream(400, "invalid_request_error", f"prompt is too long: {message}")


def http_error(status: int, message: str, retry_after: str | None = None) -> Upstream:
    kind = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error",
            404: "not_found_error", 413: "request_too_large", 429: "rate_limit_error"}.get(status, "api_error")
    return Upstream(status, kind, message, retry=status >= 500, retry_after=retry_after)
