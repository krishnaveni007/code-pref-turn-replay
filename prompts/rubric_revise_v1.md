You are repairing a grading rubric. A checker reported defects. Decide each one and repair those that hold.

{{SITUATION}}

## The rubric
{{DRAFT}}

## Defects reported
{{DEFECTS}}

## Rules
{{RULES}}

## What to do
- For each defect, decide whether the rule is really broken there. If it is, change only what the repair needs
  (rewrite, split, drop or re-mark a criterion). If it is not, leave the criterion as it is.
- Re-check every criterion you changed or added against all the rules. Keep ids stable for criteria you did not
  split or drop; give new criteria new ids. Keep at least one required criterion.
- Return the complete repaired rubric in the same JSON shape as the original (`why_pushback`, `criteria` with
  `id`, `kind`, `required`, `text`, `basis`, `evidence`, `satisfied_by`, `acceptable_alternatives`, and for
  corrections `memory_needed`). Add `"changes": ["short note per defect: held / not held, what changed"]`.

Answer with one JSON object and nothing else.
