"""History available to a memory builder for one point, with the leakage guarantee.

Cutoff = the replay turn's user-message time (`point.turn_time`), exclusive. Everything a builder sees is strictly
earlier: the user's earlier statements and turns, including same-session turns before `replay_turn`. Excluded by
construction: the replay turn itself, the point's own statement (for unprompted points it IS the replay message; for
corrections it comes after the replay turn), and anything later.

Pending messages: same-session user messages sent after the last assistant reply and before the replay message
(retries, interrupted attempts, slash-command expansions) belong to the replay turn, not to history. They are dropped
from turns, and statements made in them are dropped too (one eval point re-sent its preference 16 s earlier).
"""

from __future__ import annotations

from collections.abc import Sequence

from tre.data.models import History, HistoryStatement, ReplayPoint, Turn


class LeakageError(AssertionError):
    pass


def history_before(point: ReplayPoint, statements: Sequence[HistoryStatement], turns: Sequence[Turn]) -> History:
    """`turns` must hold the user's turns (load_turns); they are also how pending messages are found."""
    cut = point.turn_time
    tu = [t for t in turns if t.user_id == point.user_id and t.timestamp < cut]
    asst = [t.timestamp for t in tu if t.session_id == point.session_id and t.role == "assistant"]
    pending_from = max(asst) if asst else None  # same-session user turns after this belong to the replay turn

    def pending(session_id: str, ts) -> bool:
        return session_id == point.session_id and (pending_from is None or ts > pending_from)

    tu = tuple(t for t in tu if not (t.role == "user" and pending(t.session_id, t.timestamp)))
    st = tuple(s for s in statements if s.user_id == point.user_id and s.time < cut
               and s.statement_id != point.statement_id and not pending(s.session_id, s.time))
    h = History(point_id=point.point_id, statement_id=point.statement_id, user_id=point.user_id, cutoff=cut,
                statements=tuple(sorted(st, key=lambda s: (s.time, s.statement_id))),
                turns=tuple(sorted(tu, key=lambda t: (t.timestamp, t.session_id, t.turn_number, t.role))))
    check_no_leak(point, h)
    return h


def _norm(s: str) -> str:
    return " ".join(s.split())


def check_no_leak(point: ReplayPoint, h: History) -> None:
    """Raise LeakageError if the history holds anything at or after the cutoff, another user's data, the point's own
    statement, or, in the point's own session, a user turn repeating the point's statement (a retry of the replay
    message). The same words in an earlier session are a legitimate earlier statement, not leakage."""
    probs = []
    if h.cutoff != point.turn_time:
        probs.append(f"cutoff {h.cutoff} != replay turn time {point.turn_time}")
    for s in h.statements:
        if s.user_id != point.user_id:
            probs.append(f"statement {s.statement_id} is another user's")
        if s.time >= point.turn_time:
            probs.append(f"statement {s.statement_id} at {s.time} is not before the replay turn")
        if s.statement_id == point.statement_id:
            probs.append(f"statement {s.statement_id} is the point's own statement")
    own_text = [point.content] + ([point.user_message] if point.trigger == "unprompted" else [])
    banned = {_norm(x) for x in own_text if x and len(_norm(x)) >= 20}
    for t in h.turns:
        if t.user_id != point.user_id:
            probs.append(f"turn {t.session_id}#{t.turn_number} is another user's")
        if t.timestamp >= point.turn_time:
            probs.append(f"turn {t.session_id}#{t.turn_number} at {t.timestamp} is not before the replay turn")
        if t.role == "user" and t.session_id == point.session_id and _norm(t.text) in banned:
            probs.append(f"turn {t.session_id}#{t.turn_number} repeats the replay message or the point's statement")
    if probs:
        raise LeakageError(f"{point.run_key}: " + "; ".join(probs[:5]) + (f" (+{len(probs) - 5})" if len(probs) > 5
                                                                           else ""))
