"""Cached aux-model transport for third-party methods (TellOnce, LiveAsset, Mem0).

Every call is keyed by sha256(model, system, prompt) and stored as one JSON file under cache/aux_calls/<method>/, so
re-running a deterministic pipeline on the same inputs (resuming, rebuilding a cutoff from scratch) costs nothing.
Usage is tallied per tag (e.g. learning / publication / test) for the cost report: `fresh` = calls actually made,
`all` = every call the pipeline consumed (cached or not), which is what the method would cost on its own.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections import defaultdict
from pathlib import Path

from tre import config
from tre.aux import Unavailable, Usage, UsageLimit, call_text, method_model

SYSTEM = "Follow the instructions in the user message exactly."


class CachedTransport:
    def __init__(self, method: str, model: str | None = None, system: str = SYSTEM, retries: int = 3):
        self.method, self.model, self.system, self.retries = method, model or method_model(), system, retries
        self.unavailable: str | None = None
        self.dir = config.CACHE / "aux_calls" / method
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.fresh: dict[str, Usage] = defaultdict(Usage)
        self.all: dict[str, Usage] = defaultdict(Usage)
        self.calls: dict[str, int] = defaultdict(int)

    def _path(self, prompt: str) -> Path:
        h = hashlib.sha256(f"{self.model}\n{self.system}\n{prompt}".encode()).hexdigest()
        return self.dir / h[:2] / f"{h}.json"

    def call(self, prompt: str, tag: str = "default") -> str:
        p = self._path(prompt)
        if p.exists():
            d = json.loads(p.read_text())
            u = Usage(**d["usage"])
            with self._lock:
                self.all[tag].add(u)
                self.calls[tag] += 1
            return d["text"]
        err: Exception | None = None
        for _ in range(self.retries):
            try:
                text, u = call_text(prompt, system=self.system, model=self.model)
                break
            except UsageLimit as ex:
                self.unavailable = str(ex)
                raise
            except Exception as ex:  # noqa: BLE001 - transport errors are retried, then raised
                err = ex
        else:
            if isinstance(err, Unavailable):
                self.unavailable = str(err)
            raise RuntimeError(f"aux call failed after {self.retries} attempts: {err}") from err
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".tmp{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps({"text": text, "usage": u.__dict__, "tag": tag}, ensure_ascii=False))
        tmp.replace(p)
        with self._lock:
            self.fresh[tag].add(u)
            self.all[tag].add(u)
            self.calls[tag] += 1
        return text

    def check(self) -> None:
        """Third-party pipelines swallow failed calls. Raises if one failed because the model was unreachable."""
        if self.unavailable:
            raise Unavailable(f"{self.method}: {self.model} was unavailable, result discarded: {self.unavailable}")

    def tagged(self, tag: str):
        return lambda prompt: self.call(prompt, tag)

    def report(self) -> dict:
        tot = lambda d: round(sum(u.cost_usd for u in d.values()), 4)  # noqa: E731
        return {"aux_model": self.model, "aux_calls": dict(self.calls),
                "aux_cost_usd": tot(self.all), "aux_cost_fresh_usd": tot(self.fresh),
                "aux_input_tokens": sum(u.input_tokens for u in self.all.values()),
                "aux_output_tokens": sum(u.output_tokens for u in self.all.values()),
                "aux_cost_by_tag": {k: round(v.cost_usd, 4) for k, v in self.all.items()}}
