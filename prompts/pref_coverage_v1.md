Two people read the same developer message separately. One wrote down the developer's preferences in plain language.
The other tagged the message with labels from a fixed codebook. Say which labels the written preferences cover.

## The developer's words
<source>
{{SOURCE}}
</source>

## The written preferences
{{PREFERENCES}}

## The codebook labels
Each has a dimension (the kind of choice), a side (what was chosen), an object, a phase, and the words it was based on.
{{LABELS}}

## Your task
For each label give `covered_by`: the ids of the preferences that express the same choice on the same side, or an empty
list. The wording and the phase may differ. A preference that is only about the same words, but a different choice, does
not cover the label. "Specific rule" labels are covered if a preference states that rule.
For an uncovered label give `why`: "task" if the words are a request about the item being built and not a preference,
"missed" if they state a preference that nobody wrote down, or "different" if they were read as another choice.

Answer with one JSON object and nothing else:

{"labels": [{"n": 1, "covered_by": ["p1"], "why": "" | "task" | "missed" | "different", "note": "at most 15 words"}]}
