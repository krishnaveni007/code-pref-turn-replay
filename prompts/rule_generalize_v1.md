A software developer has told their coding agent the same kind of preference several times, in different situations. Below are their statements about ONE decision, all on the SAME side. Each has the developer's words, a one-sentence rule written for that single statement, and any condition they gave.

Write ONE general rule that captures what they want across all of these statements, so that an agent meeting a NEW task can apply it.

- State the behaviour to do or avoid, as an instruction to the agent, in at most two plain sentences.
- Generalise: drop details that belong to one situation only (a specific file, script, feature, library or ticket) unless the same detail recurs in several statements.
- Keep what is common: the action, the thing it applies to (code, tests, docs, commits, replies ...), and any condition or exception that recurs.
- Do not invent preferences that none of the statements support, and do not widen the scope beyond what they imply.

Decision: {{DIMENSION}} (the developer's side: {{SIDE}}). {{SIDE_DEFINITION}}
Phase in which these statements arose: {{PHASE}}

STATEMENTS
{{STATEMENTS}}

Answer with one JSON object only: {"rule": "<the general rule>"}
