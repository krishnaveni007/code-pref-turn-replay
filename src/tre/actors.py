"""Actor models: which model drives Claude Code in the replay container (`replay run --model KEY`).

The same model also writes the memory: every call a memory method makes (building, and the test-time pick) goes to the
actor's model (tre.aux.method_model), and each model has its own memory cache entries. The judge stays on
tre.aux.AUX_MODEL (Sonnet 5.5) for every actor, so scores stay comparable.

route "anthropic": the Claude account (CLAUDE_CODE_OAUTH_TOKEN), as in the first runs.
route "openai" / "gemini": Claude Code talks to a proxy on this machine (tre.proxy) that translates the Anthropic
Messages API to the provider's own API, with your OPENAI_API_KEY / GEMINI_API_KEY (or Vertex AI). The key never enters
the container. Harbor adds the proxy's host to the task's allowlist, so prebuilt tasks work unchanged.

The `[1m]` suffix is Claude Code's own switch for a 1M-token window; it is stripped before the request is sent.
Without it Claude Code assumes 200k for unknown models and compacts the restored conversation first (19 of the 85
eval turns restore more than 180k tokens).

Each non-default model has its own jobs dir and ledger (jobs/eval_<key>/, ledger/ledger.<key>.sqlite): job names,
attempt numbers and the analysis scripts identify a trial by (condition, point) only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Price:
    """USD per million tokens. A request whose prompt exceeds `long_above` tokens is billed at the long_* multiples."""
    input: float
    output: float
    cache_read: float
    cache_write: float
    long_above: int | None = None
    long_input_x: float = 1.0
    long_output_x: float = 1.0

    def cost(self, u) -> float:
        """USD of one request (tre.proxy.common.Usage)."""
        long = self.long_above is not None and u.input + u.cache_read + u.cache_write > self.long_above
        inp = u.input * self.input + u.cache_read * self.cache_read + u.cache_write * self.cache_write
        return (inp * (self.long_input_x if long else 1) + u.output * self.output *
                (self.long_output_x if long else 1)) / 1e6


@dataclass(frozen=True)
class Actor:
    key: str
    label: str
    harbor_model: str  # Harbor's -m: <provider>/<model id>[1m]
    route: str
    price: Price | None = None  # None: keep the cost Claude Code reports
    max_input: int | None = None  # below 1M: Claude Code compacts at this many tokens instead of the request failing

    @property
    def model_id(self) -> str:
        return self.harbor_model.split("/", 1)[1].removesuffix("[1m]")


DEFAULT = "sonnet-5.5"
ACTORS = {a.key: a for a in (
    Actor(DEFAULT, "Sonnet 5.5", "anthropic/claude-sonnet-5-5[1m]", "anthropic"),
    # prices: developers.openai.com/api/docs/pricing and aistudio.google.com/docs/pricing, 2026-12-29
    Actor("gpt-6.2-sol", "GPT-6.2 Sol", "openai/gpt-6.2-sol[1m]", "openai",
          Price(2.0, 10.0, 0.10, 2.5, long_above=272_000, long_input_x=2.0, long_output_x=1.5), max_input=922_000),
    Actor("gemini-4-hydrogen", "Gemini 4 Hydrogen", "gemini/gemini-4-hydrogen[1m]", "gemini",
          Price(1.5, 7.5, 0.075, 1.5)),
)}


def by_harbor_model(name: str | None) -> Actor | None:
    return next((a for a in ACTORS.values() if a.harbor_model == name), None)


def by_model_id(name: str) -> Actor | None:
    return next((a for a in ACTORS.values() if a.model_id == name), None)


def scoped(path: Path, key: str) -> Path:
    """The model's own copy of a jobs dir or ledger path; the default model keeps the original path."""
    if key == DEFAULT:
        return path
    return path.with_name(f"{path.stem}.{key}{path.suffix}" if path.suffix == ".sqlite" else f"{path.name}_{key}")
