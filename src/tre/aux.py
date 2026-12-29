"""Model calls outside the replayed turn, through headless `claude -p` with no tools, an empty working directory and no
session persistence.

AUX_MODEL (Sonnet 5.5): the judge, rubrics and analysis scripts, always.
method_model(): the memory methods (building and test-time picks). It is the actor's model (`replay --model`, set with
use_method_model), so each model is evaluated on memory it wrote itself. GPT and Gemini go through the same proxy as in
the replay (tre.proxy), started once per process.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from tre import actors, config, limit
from tre.proxy.common import Usage as TokenUsage

AUX_MODEL = "claude-sonnet-5-5"
CLAUDE_BIN = os.environ.get("TRE_CLAUDE_BIN", "claude")
_STRIP = {"CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH", "CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT",
          "CLAUDE_CODE_SESSION_ID"}
# GPT / Gemini: pinned to the level Sonnet's memory calls run at here (the claude CLI's own setting); they use a clean
# config dir and would otherwise get Claude Code's default
METHOD_EFFORT = "medium"
_CWD = tempfile.mkdtemp(prefix="tre_aux_")  # empty: no project CLAUDE.md


_method = actors.ACTORS[actors.DEFAULT]
_proxies: dict[str, tuple[str, str]] = {}
_proxy_lock = threading.Lock()


class UsageLimit(RuntimeError):
    pass


class Unavailable(RuntimeError):
    """The model could not be reached (key, quota, outage), as opposed to it refusing this one prompt. Methods that
    skip failed calls must not skip these: the memory would be silently incomplete (see CachedTransport.check)."""


def use_method_model(actor: actors.Actor) -> None:
    global _method
    _method = actor


def method_model() -> str:
    return _method.model_id


def _proxy_env(actor: actors.Actor) -> dict[str, str]:
    """Environment of a `claude -p` call to a GPT / Gemini model: this process's proxy and a clean config dir."""
    from tre.proxy.server import provider, serve
    with _proxy_lock:
        if actor.key not in _proxies:
            log = config.CACHE / "aux_calls" / f"proxy_{actor.key}.jsonl"
            log.parent.mkdir(parents=True, exist_ok=True)
            stack = contextlib.ExitStack()
            _proxies[actor.key] = stack.enter_context(serve(provider(actor), actor.price, log))
            atexit.register(stack.close)
    url, token = _proxies[actor.key]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    model = f"{actor.model_id}[1m]"
    return env | {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_AUTH_TOKEN": token, "ANTHROPIC_API_KEY": "",
                  "ANTHROPIC_DEFAULT_HAIKU_MODEL": model, "CLAUDE_CONFIG_DIR": f"{_CWD}_cfg",
                  "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}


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
    claude_account = _route(model) == "anthropic"
    for _ in range(LIMIT_RETRIES):
        if claude_account:
            limit.wait()
        try:
            return _call_text(prompt, system, timeout, model)
        except UsageLimit as ex:
            limit.hit(str(ex))
    raise UsageLimit(f"still at the usage limit after {LIMIT_RETRIES} pauses")


LIMIT_RETRIES = 12


def _route(model: str | None) -> str:
    actor = actors.by_model_id(model or AUX_MODEL)
    return actor.route if actor else "anthropic"


def _call_text(prompt: str, system: str, timeout: int, model: str | None) -> tuple[str, Usage]:
    actor = actors.by_model_id(model or AUX_MODEL)
    proxied = _route(model) != "anthropic"
    name = f"{model}[1m]" if proxied else model or AUX_MODEL
    cmd = [CLAUDE_BIN, "-p", "--model", name, "--tools", "", "--system-prompt", system, "--no-session-persistence",
           "--disable-slash-commands", "--strict-mcp-config", "--output-format", "json"]
    env = {k: v for k, v in os.environ.items() if k not in _STRIP}
    if proxied:
        cmd += ["--effort", METHOD_EFFORT]
        env = _proxy_env(actor)
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=_CWD, timeout=timeout, env=env)
        d = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as ex:
        raise Unavailable(f"claude -p gave no result: {type(ex).__name__}") from ex
    if d.get("is_error"):
        msg = str(d.get("result") or d.get("api_error_status"))
        if not proxied and limit.is_limit(msg):
            raise UsageLimit(msg)
        if d.get("api_error_status") in (400, 413, 422):  # this prompt was refused; the model itself is up
            raise RuntimeError(msg[:300])
        raise Unavailable(msg[:300])
    u = Usage(cost_usd=d.get("total_cost_usd") or 0.0)
    if proxied:  # Claude Code prices unknown models at its own default rates
        u.cost_usd = 0.0
    for mu in (d.get("modelUsage") or {}).values():
        if proxied:
            u.cost_usd += actor.price.cost(TokenUsage(mu.get("inputTokens", 0), mu.get("cacheReadInputTokens", 0),
                                                      mu.get("cacheCreationInputTokens", 0),
                                                      mu.get("outputTokens", 0)))
        u.input_tokens += mu.get("inputTokens", 0) + mu.get("cacheCreationInputTokens", 0)
        u.cache_read_tokens += mu.get("cacheReadInputTokens", 0)
        u.output_tokens += mu.get("outputTokens", 0)
    return d["result"], u


def call_json(prompt: str, system: str = "You are a careful annotator. Answer with a single JSON object.",
              timeout: int = 900, model: str | None = None) -> tuple[dict, Usage]:
    text, u = call_text(prompt, system=system, timeout=timeout, model=model)
    return parse_json(text), u
