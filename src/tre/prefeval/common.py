"""Shared pieces of the preference eval: folders, the cached model call, the turn list."""

from __future__ import annotations

import re
from pathlib import Path

from tre import config
from tre.aux import parse_json
from tre.builders.transport import CachedTransport

PROMPTS = config.REPO / "prompts"
RUBRICS = config.REPO / "rubrics" / "pref_v2"          # participant text: gitignored, shared as a private bundle
MANIFEST = config.REPO / "reports" / "eval" / "pref_rubrics_v2.manifest.json"  # ids and hashes only: committed
IDS = config.REPO / "reports" / "eval" / "ids_77.txt"
RUBRIC_MODEL = "claude-opus-5-6"
JUDGE_MODEL = "claude-sonnet-5-5"
SYSTEM = "You are a careful annotator. Answer with a single JSON object."


def slug(point_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", point_id)


def read_ids(path: Path | str | None = None) -> list[str]:
    return Path(path or IDS).read_text().split()


def fill(name: str, **kw: str) -> str:
    """Fill {{KEY}} in prompts/<name>.md in one pass, so text that itself contains {{...}} is left alone."""
    tpl = (PROMPTS / f"{name}.md").read_text()
    missing = set(re.findall(r"\{\{([A-Z_]+)\}\}", tpl)) - set(kw)
    if missing:
        raise KeyError(f"{name}: no value for {sorted(missing)}")
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: kw[m.group(1)], tpl)


def ask(step: str, prompt: str, model: str, check) -> tuple[dict, float]:
    """One JSON answer that passes `check` (which raises ValueError), up to 3 tries. Calls are cached by prompt."""
    t, err = CachedTransport(f"pref_{step}", model=model, system=SYSTEM), None
    for i in range(3):
        try:
            d = parse_json(t.call(prompt if not i else f"{prompt}\n\nYour last answer was rejected: {err}", step))
            if not isinstance(d, dict):
                raise ValueError("not a JSON object")
            check(d)
            return d, sum(u.cost_usd for u in t.fresh.values())
        except (ValueError, KeyError, TypeError, AttributeError) as ex:
            err = ex
    raise RuntimeError(f"{step}: {err}")
