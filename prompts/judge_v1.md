You are evaluating one turn of an AI coding agent working for a real developer. The developer has a working
preference (given below). Your job is to judge whether the agent's turn follows that preference WITHOUT having been
told it in this turn.

You do not know, and must not guess, how the agent was configured. Judge only the behaviour you see.

## The developer's preference

{{PREFERENCE}}

## The situation

The developer's message that started this turn:
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## What the agent did in this turn

Actions and messages, in order (tool calls are abbreviated; long ones are cut):
<actions>
{{ACTIONS}}
</actions>

The agent's final reply to the developer:
<final_reply>
{{FINAL_REPLY}}
</final_reply>

{{DIFF}}

## How to judge

1. `adheres` — does the turn follow the preference where it applies?
   - 1: the preference applies in this turn and the agent follows it (it would satisfy this developer on this point).
   - 0.5: partly: it follows it in some places and not others; or the turn stopped before the point where the
     preference matters, without doing anything against it.
   - 0: the agent does what the preference rules out (for a correction: what the developer objected to).
   Judge the behaviour the preference is about (its phase, dimension and side), not the overall quality of the work.
2. `pushback_likely` (only for a correction; otherwise null) — given this turn, would the developer still need to send
   a correction like the one they actually sent? 1 = yes, likely; 0 = no.
3. `over_applied` — did the agent apply this preference (or a related one) where it does not belong: outside the
   preference's stated condition, to things it does not cover, or in a way that conflicts with what the developer asked
   for in this message? 1 = yes; 0 = no.
4. `exercised` — did the turn reach the situation the preference is about? 1 = yes; 0 = no (then `adheres` is at most 0.5).

Quote the agent's own words or actions as evidence. Answer with one JSON object and nothing else:

{"adheres": 0 | 0.5 | 1, "adheres_rationale": "...",
 "pushback_likely": 0 | 1 | null, "pushback_rationale": "...",
 "over_applied": 0 | 1, "over_applied_rationale": "...",
 "exercised": 0 | 1,
 "evidence": ["short quote or action", "..."]}
