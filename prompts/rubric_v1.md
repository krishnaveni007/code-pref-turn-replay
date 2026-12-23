You are building a grading rubric from one real moment in a coding session. A developer sent a message, an AI coding
agent took a turn, and the developer then pushed back. Your rubric will later be used to decide, for OTHER agent
turns answering the same developer message, whether the same pushback would still be needed.

## The developer's message
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## What the agent did (original turn)
<actions>
{{ACTIONS}}
</actions>
<final_reply>
{{FINAL_REPLY}}
</final_reply>

## The developer's pushback
<pushback>
{{PUSHBACK}}
</pushback>

{{FOLLOWUP}}

## What the developer objected to in the turn above
<objected_to>
{{CORRECTS}}
</objected_to>

## The preference behind the pushback
{{PREFERENCE}}

## Rules
{{RULES}}

## Your task
Work out WHY the developer pushed back, then write criteria that separate turns that would draw the same pushback
from turns that would not.

- Anchor the required criteria on what the developer objected to (rule 12). The rest of the pushback tells you what
  they wanted instead, which supports the criteria but is not by itself a requirement.
- Each criterion must be observable in a turn's actions, plan or final reply (not in the quality of the code).
- Each must be specific to this situation, phrased so two graders reach the same verdict. Name the concrete
  behaviour, not the general virtue.
- `do` criteria: behaviour the developer wanted that the original turn lacked. `avoid` criteria: behaviour the
  developer objected to. Only mark a criterion `required` if the pushback would very likely recur without it.
- Phrase each criterion as the developer's INTENT (what they need), not as the original agent's specific mistake.
  Give each its own `satisfied_by`: 1-3 concrete different routes that would also meet it, so a turn that meets the
  intent another way is not penalised. A criterion about a situation the turn may legitimately never reach (for
  example because the agent asked a question first) should say so in its text.
- `acceptable_alternatives`: whole-turn behaviours that would resolve the developer's objection by a different route.
- `memory_needed`: the developer PREFERENCE this pushback reveals, written as a standing note about this developer
  that an agent could read before the turn (for example "Wants replies short enough to read without scrolling; offer
  detail on request."). It must be knowledge about what the developer likes or dislikes and when it applies, general
  enough to hold beyond this one task. Not a description of this task, its files or the fix, and not an instruction
  about this specific message. One or two sentences. Do not mention a rubric.

Apply the rules to every criterion. Answer with one JSON object and nothing else:

{"why_pushback": "...",
 "criteria": [{"id": "c1", "kind": "do" | "avoid", "required": true | false, "text": "...",
               "basis": "asked" | "revealed", "evidence": "quote of the developer's words",
               "satisfied_by": ["..."]}],
 "acceptable_alternatives": ["..."],
 "memory_needed": "..."}
