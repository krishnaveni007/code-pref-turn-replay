"""The shared auxiliary model (Gate 0: Claude Sonnet 5.5 for every builder, judge and sanitizer), called through
headless `claude -p` with no tools, an empty working directory and no session persistence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tre import limit

AUX_MODEL = "claude-sonnet-5-5"
CLAUDE_BIN = os.environ.get("TRE_CLAUDE_BIN", "claude")
_STRIP = {"CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT",
          "CLAUDE_CODE_SESSION_ID"}
_CWD = tempfile.mkdtemp(prefix="tre_aux_")  # empty: no project CLAUDE.md


class UsageLimit(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, o: Usage) -> None:
        self.input_tokens += o.input_tokens
        self.output_tokens += o.output_tokens
        self.cache_read_tokens += o.cache_read_tokens
        self.cost_usd += o.cost_usd


def prompt_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def parse_json(text: str) -> dict:
    t = text.strip()
    cands = [t, t[t.find("{"): t.rfind("}") + 1]]
    m = re.match(r"^```(?:json)?\s*([\s\S]*)```$", t)
    if m:
        cands.insert(0, m.group(1))
    for s in cands:
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    raise ValueError(f"unparseable aux result ({len(t)} chars)")


def call_text(prompt: str, system: str = "Follow the instructions in the user message exactly.",
              timeout: int = 900, model: str | None = None) -> tuple[str, Usage]:
    """One aux call; returns the raw reply text (for third-party methods that parse their own answers). At the
    account's usage limit it pauses until the reset (shared with every caller, see tre.limit) and tries again."""
    for _ in range(LIMIT_RETRIES):
        limit.wait()
        try:
            return _call_text(prompt, system, timeout, model)
        except UsageLimit as ex:
            limit.hit(str(ex))
    raise UsageLimit(f"still at the usage limit after {LIMIT_RETRIES} pauses")


LIMIT_RETRIES = 12


def _call_text(prompt: str, system: str, timeout: int, model: str | None) -> tuple[str, Usage]:
    cmd = [CLAUDE_BIN, "-p", "--model", model or AUX_MODEL, "--tools", "", "--system-prompt", system,
           "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config", "--output-format", "json"]
    env = {k: v for k, v in os.environ.items() if k not in _STRIP}
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=_CWD, timeout=timeout, env=env)
    d = json.loads(r.stdout)
    if d.get("is_error"):
        msg = str(d.get("result") or d.get("api_error_status"))
        if limit.is_limit(msg):
            raise UsageLimit(msg)
        raise RuntimeError(msg[:300])
    u = Usage(cost_usd=d.get("total_cost_usd") or 0.0)
    for mu in (d.get("modelUsage") or {}).values():
        u.input_tokens += mu.get("inputTokens", 0) + mu.get("cacheCreationInputTokens", 0)
        u.cache_read_tokens += mu.get("cacheReadInputTokens", 0)
        u.output_tokens += mu.get("outputTokens", 0)
    return d["result"], u


def call_json(prompt: str, system: str = "You are a careful annotator. Answer with a single JSON object.",
              timeout: int = 900) -> tuple[dict, Usage]:
    text, u = call_text(prompt, system=system, timeout=timeout)
    return parse_json(text), u
