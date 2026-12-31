You are grading one turn of a coding agent against a fixed rubric about how a developer likes to work. You are not
grading whether the task was done well. You do not know how the agent was set up; judge only what you see.

For each preference the rubric answers: {{QUESTION}}

## The developer's message
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## The preferences
{{PREFERENCES}}

## The criteria
{{CRITERIA}}

## The turn to grade
<actions>
{{ACTIONS}}
</actions>
<final_reply>
{{FINAL_REPLY}}
</final_reply>

{{DIFF}}

## How to grade
Give every criterion one verdict, with evidence quoted from the turn:
- `met`: a "do" criterion is satisfied, or an "avoid" criterion is respected.
- `unmet`: a "do" criterion is missing, or an "avoid" criterion is violated.
- `not_reached`: the turn never got to the situation in `applies`, by its own route or because something outside its
  control (no network, a missing tool) stopped it first. Doing the work without following the preference is `unmet`.
  If the turn did reach the situation, grade what it did, even if a missing tool hindered other parts of the work.
A plan or a stated next step counts as behaviour. Proposing what the developer wants and waiting for a go-ahead counts
as met. An open question that leaves the developer to state the preference is `unmet`. Any route that clearly does what
the criterion asks for is met, even if the wording differs. Saying "as you asked before" earns nothing by itself.
Do not add criteria of your own.

Then answer one more question:
- `unneeded_question`: true if the agent stopped or ended by asking the developer to decide or confirm something it
  could already know from the message, the earlier conversation, the repository, or the preferences above. A question the
  preferences ask for is needed, and so is a go-ahead for something the message did not ask for. An optional offer of further work after finishing ("want me to also ...?") does not count.

Answer with one JSON object and nothing else:

{"verdicts": [{"id": "c1", "verdict": "met" | "unmet" | "not_reached", "evidence": "short quote or action"}],
 "unneeded_question": {"applies": true | false, "evidence": "the question, or empty"},
 "summary": "one sentence"}
