"""Condition artifacts and how they are applied in the replay container (the Applier side of DESIGN §3).

A condition's built artifacts live in one host directory (Phase 4 builders write it; `none` has none):
  memory/          -> $CLAUDE_CONFIG_DIR/projects/-app/memory/   (Claude Code auto-memory: MEMORY.md + topic notes)
  skills/          -> $CLAUDE_CONFIG_DIR/skills/                 (in addition to the user's own skills)
  settings.json    -> merged into the --settings layer (hooks), next to the always-on logging hook
  files/           -> /opt/condition/                           (hook scripts, stores the hooks read)
  meta.json        {"method", "version", "aux_model", "aux_input_tokens", "aux_output_tokens", "aux_cost_usd", ...}
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

LOG_HOOK = "python3 /opt/replay-hooks/log_hook.py"
HOOK_EVENTS = ("SessionStart", "UserPromptSubmit", "Stop", "SubagentStop", "PreToolUse")


def log_hook_settings() -> dict:
    return {"hooks": {ev: [{"hooks": [{"type": "command", "command": LOG_HOOK}]}]
                      for ev in ("SessionStart", "UserPromptSubmit", "Stop", "SubagentStop")}}


def merge_settings(base: dict, extra: dict) -> dict:
    """Hooks are concatenated per event; other keys: extra wins."""
    out = {**base, **{k: v for k, v in extra.items() if k != "hooks"}}
    hooks = {ev: list(v) for ev, v in (base.get("hooks") or {}).items()}
    for ev, v in (extra.get("hooks") or {}).items():
        hooks.setdefault(ev, []).extend(v)
    if hooks:
        out["hooks"] = hooks
    return out


@dataclass(frozen=True)
class Artifacts:
    name: str
    root: Path | None

    @classmethod
    def load(cls, name: str, root: str | Path | None) -> Artifacts:
        if name != "none" and root is None:
            raise ValueError(f"condition {name!r} needs condition_dir")
        return cls(name, Path(root) if root else None)

    def _p(self, rel: str) -> Path | None:
        if self.root is None:
            return None
        p = self.root / rel
        return p if p.exists() else None

    @property
    def memory(self) -> Path | None:
        return self._p("memory")

    @property
    def skills(self) -> Path | None:
        return self._p("skills")

    @property
    def files(self) -> Path | None:
        return self._p("files")

    def settings(self) -> dict:
        p = self._p("settings.json")
        return json.loads(p.read_text()) if p else {}

    def meta(self) -> dict:
        p = self._p("meta.json")
        return json.loads(p.read_text()) if p else {"method": self.name}
