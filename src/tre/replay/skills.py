"""The user's own skills, as observed in SWE-chat, installed in every condition (Gate 0 decision).

Only skill versions seen for that user at or before the point's replay turn (or anywhere in the point's own session)
are used, so a skill written later cannot carry a preference the user had not stated yet. Bodies come from
`skill_definitions.skill_body` (no frontmatter there; a minimal one is added). Plugin-namespaced skills
(`plugin:skill`) are installed under their unqualified name.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

import pandas as pd

from tre import config


@cache
def _tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    sw = config.swechat_dir()
    d = pd.read_parquet(sw / "skill_definitions.parquet",
                        columns=["definition_id", "unqualified_name", "skill_body", "body_available"])
    i = pd.read_parquet(sw / "skill_invocations.parquet", columns=["definition_id", "session_id", "timestamp"])
    s = pd.read_parquet(sw / "sessions.parquet", columns=["session_id", "user_id"])
    i = i.merge(s, on="session_id", how="left")
    i["ts"] = pd.to_datetime(i.timestamp, errors="coerce", utc=True, format="mixed")
    return d[d.body_available.fillna(False)], i


def for_point(point) -> dict[str, str]:
    """name -> body of the latest observed version (by invocation time) available to the user at the point."""
    defs, inv = _tables()
    t = pd.Timestamp(point.turn_time)
    mine = inv[(inv.user_id == point.user_id) & ((inv.ts <= t) | (inv.session_id == point.session_id))]
    m = mine.merge(defs, on="definition_id").sort_values("ts", na_position="first")
    return {r.unqualified_name: r.skill_body for r in m.itertuples() if r.skill_body}


def write(skills: dict[str, str], dest: Path) -> list[str]:
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for name, body in sorted(skills.items()):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "-", name)
        first = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith("#")), name)
        desc = first.replace('"', "'")[:200]
        (dest / safe).mkdir(parents=True, exist_ok=True)
        (dest / safe / "SKILL.md").write_text(f'---\nname: {safe}\ndescription: "{desc}"\n---\n\n{body}\n')
        out.append(safe)
    return out
