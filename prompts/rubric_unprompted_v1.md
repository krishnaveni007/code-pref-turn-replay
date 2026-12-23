You are building a grading rubric from one real moment in a coding session. A developer wrote a message that
contained a working preference, stated up front. An AI coding agent then took a turn. Your rubric will later be used
to grade OTHER agent turns that answer the same message WITHOUT the sentence stating the preference, to decide
whether they behave as the developer wanted anyway.

## The developer's original message (with the preference)
<message>
{{MESSAGE}}
</message>

The part stating the preference (this is what replayed agents will not see):
<preference_prose>
{{PROSE}}
</preference_prose>

{{CONTEXT}}

## What the agent did in this turn (it saw the preference)
<actions>
{{ACTIONS}}
</actions>
<final_reply>
{{FINAL_REPLY}}
</final_reply>

## The preference
{{PREFERENCE}}

## Rules
{{RULES}}

## Your task
Write criteria that separate turns that follow the stated preference from turns that do not.

- Ground them in the preference prose and in how this turn behaved. This agent saw the preference, but it may not
  have followed it fully: use its behaviour as one example of compliance, not as proof.
- Each criterion must be observable in a turn's actions, plan or final reply, specific to this situation, and phrased
  so two graders reach the same verdict. Respect the preference's condition: if it only applies in some situations,
  say in the criterion what those are, so a turn that never reaches them can be marked n/a.
- `do` criteria: behaviour the preference asks for. `avoid` criteria: behaviour it rules out. Only mark a criterion
  `required` if skipping it would mean the preference was not followed.
- Phrase each criterion as the developer's INTENT, and give each its own `satisfied_by`: 1-3 concrete different
  routes that would also meet it.
- `acceptable_alternatives`: whole-turn behaviours that would also follow the preference by a different route.
- `why_pushback`: what the developer would have had to say, or correct, if the agent had not followed this
  preference (one or two sentences).

Apply the rules to every criterion. Answer with one JSON object and nothing else:

{"why_pushback": "...",
 "criteria": [{"id": "c1", "kind": "do" | "avoid", "required": true | false, "text": "...",
               "basis": "asked" | "revealed", "evidence": "quote of the developer's words",
               "satisfied_by": ["..."]}],
 "acceptable_alternatives": ["..."]}
