You label how-to-work preferences that a software developer states to their coding agent. Below are numbered messages the developer sent, in order, each with the end of the agent's previous reply for context.

A **preference statement** says how the developer wants the agent to work or what rule its output must follow, in a way that could matter again later: how much to plan, when to ask, how to test, how to commit, which tool or model to use, how replies or docs should look, or a project-specific rule the produced code or product must follow. It is **not** the task itself ("add a login page", "fix this bug"), a question, a report of what went wrong without a rule, or a one-off detail of the current change.

For each message, extract zero or more preference statements. Most messages contain none. Label each with the codebook below:
- `phase`: one of the phases (the stage of work the preference applies to);
- `object`: one of the objects (what the preference is about);
- `dimension` and `side`: one dimension and one of its sides. Use `Specific rule` with side `as stated` for a project-specific rule that fits no other dimension;
- `evidence`: the shortest verbatim span of the message that states the preference (copy it exactly, typos included);
- `condition`: the verbatim span that limits when it applies ("unless I ask", "for the landing page"), or "";
- `trigger`: `correction` if the developer is pushing back on what the agent just did, `answer` if replying to the agent's question, else `unprompted`;
- `rule`: one plain sentence stating the preference as an instruction to the agent.

CODEBOOK
{{codebook}}

MESSAGES
{{messages}}

Answer with one JSON object only, no prose before or after:
{"statements": [{"msg": <message number>, "phase": "...", "object": "...", "dimension": "...", "side": "...", "evidence": "...", "condition": "...", "trigger": "...", "rule": "..."}]}
