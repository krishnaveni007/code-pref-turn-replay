"""Point filters. Every argument is optional; a value or a collection of values selects matching points.

`manner` here means the trigger (correction | unprompted), as in the build prompt's "manner × history_level".
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from tre.data.models import ReplayPoint

Sel = str | Collection[str] | None


def _match(v, sel: Sel) -> bool:
    if sel is None:
        return True
    if isinstance(sel, str):
        return v == sel
    return v in sel


def select(points: Sequence[ReplayPoint], *, agent: Sel = None, user: Sel = None, manner: Sel = None,
           history_level: Sel = None, reconstruction_status: Sel = None, replay_class: Sel = None,
           cc_native: bool | None = None, eval_set: bool | None = True) -> list[ReplayPoint]:
    """Default: the eval set only (eval_set=True). Pass eval_set=None for all pool points."""
    return [p for p in points
            if _match(p.agent, agent) and _match(p.user_id, user) and _match(p.trigger, manner)
            and _match(p.history_level, history_level) and _match(p.reconstruction_status, reconstruction_status)
            and _match(p.replay_class, replay_class)
            and (cc_native is None or p.cc_native_covered == cc_native)
            and (eval_set is None or p.in_eval_set == eval_set)]
