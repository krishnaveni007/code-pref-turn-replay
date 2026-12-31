"""Data models. One `ReplayPoint` per preference statement (a pool point_id can carry two statements; they need
different replay messages, so the unit of a run is the statement)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Trigger = Literal["correction", "unprompted"]
HistoryLevel = Literal["same_phase_dimension_side", "same_dimension_side", "same_dimension"]
ReplayClass = Literal["clean", "fixable_stub", "fixable_git", "blocked"]


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Label(_M):
    phase: str  # codebook "stage"
    object: str
    dimension: str  # canonical (renamed) name
    side: str
    evidence: str = ""


class Labels(_M):
    """The labels of one statement."""

    items: tuple[Label, ...]

    @property
    def dimensions(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(lab.dimension for lab in self.items))

    @property
    def cells(self) -> tuple[tuple[str, str], ...]:
        """(phase, dimension) pairs, the memory key."""
        return tuple(dict.fromkeys((lab.phase, lab.dimension) for lab in self.items))


class HistoryStatement(_M):
    """A labelled preference statement (prefs/eval_user_statements.jsonl)."""

    statement_id: int
    user_id: str
    session_id: str
    turn_number: int
    time: datetime
    agent: str
    repo_id: str
    trigger: str  # correction | unprompted | answer | ...
    content: str
    manner: str = ""
    corrects: str = ""
    condition: str = ""
    labels: Labels


class Turn(_M):
    """One conversational turn of a user's SWE-chat session (user prompt or assistant response)."""

    user_id: str
    session_id: str
    turn_number: int  # SWE-chat turn_number (not the pool's human-turn index)
    role: Literal["user", "assistant"]
    timestamp: datetime  # the turn's time, or for untimed turns the next timed turn's (an upper bound)
    time_imputed: bool = False
    text: str
    agent: str = ""
    repo_id: str = ""


class ReplayPoint(_M):
    # identity
    point_id: str  # swechat::<session_id>::t<replay_turn>
    statement_id: int
    user_id: str
    user_pseudonym: str
    agent: str
    repo_id: str
    session_id: str
    replay_turn: int
    statement_turn: int
    # times: cutoff for history is turn_time (the replay turn's user message)
    time: datetime  # statement time (= turn_time for unprompted; the correction's time for corrections)
    turn_time: datetime
    # preference
    trigger: Trigger
    history_level: HistoryLevel
    reconstruction_status: str
    content: str
    manner: str = ""
    corrects: str = ""
    condition: str = ""
    labels: Labels
    n_prior_statements: int = 0
    # harness (eval_points.jsonl)
    user_message: str
    slash_expansion: str | None = None
    next_user_message: str = ""
    start_commit: str
    head_commit_at_turn: str | None = None
    start_branch: str | None = None  # checked-out branch, when the transcript format does not record it
    start_pushed: str | None = None  # commit origin has for start_branch
    context_line_range: tuple[int, int] | None = None  # [start, end), 0-based
    turn_line_range: tuple[int, int]
    original_n_subagent_calls: int = 0
    # Phase 0 audits (reports/)
    repo_reachable: bool = True
    replay_class: ReplayClass | None = None
    replay_reasons: tuple[str, ...] = ()
    sanitize_status: str | None = None  # unprompted only: ok | flag | missing
    replay_message: str | None = None  # message to send at replay (sanitized for unprompted); None if unavailable
    preference_text: str | None = None  # unprompted: the removed words, when a word diff of the messages garbles them
    cc_native_covered: bool = False
    in_eval_set: bool = False
    exclude_reasons: tuple[str, ...] = Field(default=())

    @property
    def run_key(self) -> str:
        return f"{self.point_id}#{self.statement_id}"


class History(_M):
    """What a memory builder may see for one point: strictly before `cutoff` (the replay turn's start)."""

    point_id: str
    statement_id: int
    user_id: str
    cutoff: datetime
    statements: tuple[HistoryStatement, ...]
    turns: tuple[Turn, ...]
