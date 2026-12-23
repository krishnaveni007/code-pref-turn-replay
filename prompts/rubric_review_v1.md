You are checking a grading rubric against the situation it was built from. Do not rewrite it.

{{SITUATION}}

## The rubric to check
{{DRAFT}}

## Rules
{{RULES}}

## What to do
1. Read the situation, then the rubric.
2. For each criterion, check it against every rule. Also check the rubric as a whole: are the required criteria
   enough to say whether the developer's objection or preference still stands, and is anything required that need
   not be?
   For a correction: does every required criterion trace to what the developer objected to (rule 12)? A required
   criterion that only a later, new request in the pushback supports is a defect. Does any criterion carry a
   number the developer never gave (rule 11)?
3. Report each defect you can SHOW: quote the criterion text and the situation text that proves the problem. Leave
   out anything you cannot show. The rubric's own reasons and `evidence` fields are claims, not proof: check each
   quote really is in the developer's words.
4. If the rubric has no defect, return an empty list.

Answer with one JSON object and nothing else:

{"defects": [{"rule": 1-12 | 0, "criterion_ids": ["c1"], "problem": "quote + what is wrong", "fix": "one sentence"}]}

Use rule 0 for a whole-rubric problem (missing coverage, wrong required marks).
