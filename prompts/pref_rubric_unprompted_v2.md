You are writing a short grading rubric for one real moment in a coding session. A developer sent a message that said
how they wanted the work done. That instruction has been removed, and OTHER agents will answer the shortened message
without knowing anything was removed. For each preference below the rubric answers one question:

  Did the agent do it anyway, so that the developer could have left the instruction out?

It does not measure whether the task was done well, or whether the developer would have anything else to say.

## The shortened message the graded agents answer
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## The original turn
This agent HAD been given the instruction, so it is not an example of what an agent does without it. It may or may not
have followed it. Use it only to see what the work involved.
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
"if_reached" needs an `applies_when` that names the situation. Do not fail a turn for not mentioning the instruction:
the agent never saw it. Judge what it did.

Answer with one JSON object and nothing else:

{"criteria": [{"id": "c1", "preference_id": "p1", "kind": "do" | "avoid", "text": "...",
               "applies_when": "always" | "the situation this turn must reach first",
               "met_example": "a concrete turn that meets it", "unmet_example": "a concrete turn that does not",
               "knowable": "how an agent that had read only the memory would know to do this"}]}
