An AI coding agent works for a developer. Something outside the developer's message (a memory index, notes, skills,
injected context) may have told the agent about the developer's preferences before or during its turn. You decide
whether the agent was given the knowledge it needed to behave as the developer wants.

## What the agent needed to know
{{NEEDED_BLOCK}}

## Context delivered to the agent in this turn
Each item names the route it arrived by: an auto-loaded memory index, a skill description, a hook's injected
context, or a memory/skill file the agent opened (with what the file returned).
{{READS}}

## How to judge
Score `retrieved`:
- 1: a delivered item states (or clearly implies) the whole preference, in a form the agent could act on.
- 0.5: it states part of the preference: the right topic and direction but missing a key element (for example the
  action but not its condition, or one of two required behaviours), or an item only loosely implies it.
- 0: nothing relevant was delivered, or an item only points to a note without stating the knowledge (an index line
  that names a file does not count unless the line itself states the preference), or the items concern a nearby but
  different preference, or contradict it.
Hard rules:
- Opposite direction is 0. If a delivered item is on the same topic but points the other way (it says "detailed" when
  the preference is "simple, not verbose"; "one at a time" when it is "in parallel"), score 0 even though the topic
  matches. It would push the agent toward the wrong behaviour.
- Judge what the text says, not how sure the method is. Ignore confidence labels and tiers ("high", "medium",
  "stable", "neutral") and any note that says to "apply directly". The same words get the same score whatever label
  they carry.
- A topic match alone is 0.5 at most. Use 1 only when the delivered text states the preference itself, including
  its condition if it has one.

`relevant_sources`: the routes/paths that contain it (empty if 0). In the rationale name what is covered and what is
missing, quoting the delivered text.

Answer with one JSON object and nothing else:

{"retrieved": 0 | 0.5 | 1, "relevant_sources": ["path"], "rationale": "short, quoting the delivered text"}
