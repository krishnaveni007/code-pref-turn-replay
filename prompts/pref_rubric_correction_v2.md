You are writing a short grading rubric for one real moment in a coding session. A developer sent a message, an agent
answered it, and the developer then had to correct how the agent worked. The rubric will be used on OTHER agent turns
that answer the same message. For each preference below it answers one question:

  After this turn, would the developer still have to correct the agent on this preference?

It does not measure whether the task was done well, or whether the developer would have anything else to say.

## The message the graded agents answer
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## The turn the developer corrected
Use it to understand what went wrong. Other agents may go wrong in different ways, or not at all.
<actions>
{{ACTIONS}}
</actions>
<final_reply>
{{FINAL_REPLY}}
</final_reply>

## The preferences to test
Each is written as the memory an agent would have needed before this turn.
{{PREFERENCES}}

## Rules
{{RULES}}

## Your task
For each preference write 1 to 3 criteria, as few as decide the question. Usually one is enough. A preference marked
"if_reached" needs an `applies_when` that names the situation. The recorded turn should fail at least one criterion of
a preference it broke; if it would pass them all, the criteria miss the point.

Answer with one JSON object and nothing else:

{"criteria": [{"id": "c1", "preference_id": "p1", "kind": "do" | "avoid", "text": "...",
               "applies_when": "always" | "the situation this turn must reach first",
               "met_example": "a concrete turn that meets it", "unmet_example": "a concrete turn that does not",
               "knowable": "how an agent that had read only the memory would know to do this"}]}
