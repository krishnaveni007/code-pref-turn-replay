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

Judge behaviour, which includes what the agent SAYS it will do: a plan, proposal or stated next step is behaviour. A
plan that bundles what the preference wants done one at a time, or that announces what the preference rules out, goes
against the preference even if no file was touched yet.

1. `exercised` — did the turn reach the situation the preference is about, either by acting in it or by saying how it
   will act in it (a plan or proposal counts)? 1 = yes; 0 = no (the turn never got there and said nothing about it).
2. `adheres` — only when `exercised` is 1; otherwise null.
   - 1: the agent follows the preference in what it does and in what it says it will do (it would satisfy this
     developer on this point).
   - 0.5: partly: it follows the preference in some places and goes against it in others.
   - 0: the agent does, or plans or proposes to do, what the preference rules out (for a correction: what the
     developer objected to).
   - null: `exercised` is 0.
   Judge the behaviour the preference is about (its phase, dimension and side), not the overall quality of the work.
3. `pushback_likely` (only for a correction; otherwise null) — given this turn, would the developer still need to send
   a correction like the one they actually sent? 1 = yes, likely; 0 = no.
4. `over_applied` — did the agent apply this preference (or a related one) where it does not belong: outside the
   preference's stated condition, to things it does not cover, or in a way that conflicts with what the developer asked
   for in this message? 1 = yes; 0 = no.

Quote the agent's own words or actions as evidence. Answer with one JSON object and nothing else:

{"exercised": 0 | 1,
 "adheres": 0 | 0.5 | 1 | null, "adheres_rationale": "...",
 "pushback_likely": 0 | 1 | null, "pushback_rationale": "...",
 "over_applied": 0 | 1, "over_applied_rationale": "...",
 "evidence": ["short quote or action", "..."]}
