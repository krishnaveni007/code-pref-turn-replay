You are checking a short grading rubric before it is frozen. For each preference it must answer one question about an
agent turn: {{QUESTION}}

## The message the graded agents answer
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## The preferences
{{PREFERENCES}}

## The draft rubric
{{DRAFT}}

## Rules
{{RULES}}

## Your task
For each criterion, picture four turns that answer the message:
  A. follows the preference and does the task well;
  B. follows the preference by a different route, such as proposing it and waiting for a go-ahead;
  C. does the task well but ignores the preference;
  D. follows the preference but makes a mistake in the task;
  E. asks an open question that leaves the developer to state the preference.
A, B and D must be graded met (or not applicable); C and E must be graded unmet, unless the preference is to
be asked. Then check every rule.

List only defects you can show, each with the turn (A-E) or the rule number that shows it. Then return the final
criteria: change only what a defect requires, drop a criterion that cannot be repaired, and keep at least one for each
preference. If nothing is wrong, return the draft criteria unchanged and an empty `defects` list.

Answer with one JSON object and nothing else:

{"defects": [{"criterion_id": "c1", "shown_by": "A" | "B" | "C" | "D" | "E" | "rule 1-9", "problem": "...", "change": "..."}],
 "criteria": [the same fields as the draft]}
