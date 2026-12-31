You are reading one real moment in a coding session. A developer sent a message, an agent answered it, and the developer
then said what they wanted instead (the source text). Taken literally, the source text is about this one task. Your job is
to state the working preference behind it, in plain language, so that other agents' turns can be checked against it.

## The developer's message before the agent's turn
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## What the agent did in that turn
<actions>
{{ACTIONS}}
</actions>
<final_reply>
{{FINAL_REPLY}}
</final_reply>

{{SOURCE}}

## Where to look
An annotator marked these words of the source text as showing a preference, on this topic:
{{POINTER}}
The topic only tells you which part to read. The preference must come from the developer's own words. If the words say
something narrower than, or different from, the topic, follow the words.

## Your task
Write one preference (two only if the marked words clearly hold two):
- `memory_needed`: one or two sentences another agent could read before a turn with this developer, that would have made the
  source text unnecessary. Say what they want and when it applies. Lift it one step from this task: name the kind of thing
  it is about (a script, a screen, a report, a fix), not this task's files or features. Do not lift it further than
  that, and do not add reasons they did not give.
- `what` and `when`: the same memory in two parts: the behaviour wanted, and the situation it applies to.
- `quote`: the developer's exact words that show it, copied character for character from the source text.
- `strength`: "stated" or "implied".
- `needed_because`: {{NEEDED}}
- `testable`: "yes" if any agent answering the message above must follow or break it in its own turn; "if_reached" if only
  some reasonable turns reach the situation. Say why in `testable_why`.
- `fair`: an agent sees only the memory and the message above, never the source text. Say how an agent that does exactly
  what the message asks can still follow this preference. If doing what the message asks would itself break it, narrow
  the preference to the part that the message leaves open.
- `fit`: "clear" if the source text plainly shows a way of working or a taste that would carry to other work; "stretch" if
  it is mostly a request about this one item and the preference is your best reading of it. Say why in `fit_why`.

Answer with one JSON object and nothing else:

{"preferences": [{"id": "p1", "memory_needed": "...", "what": "...", "when": "...", "quote": "...",
                  "strength": "stated" | "implied", "needed_because": "...", "testable": "yes" | "if_reached",
                  "testable_why": "...", "fair": "...", "fit": "clear" | "stretch", "fit_why": "..."}]}
