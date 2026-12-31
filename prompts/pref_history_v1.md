You are checking whether a developer had already told a coding agent something before a given moment.

## The preferences to look for
Each is written as the memory an agent would have needed, in two parts: what the developer wants, and when it applies.
{{PREFERENCES}}

## What the developer said earlier
Oldest first. Each line is one thing they told an agent in an earlier message, with its date.
{{STATEMENTS}}

## Your task
For each preference, list the earlier statements that are about the same choice. Leave out statements that only share a
topic or a word with it. For each one listed give:
- `direction`: "same" if following it would lead to what the preference asks for; "opposite" if it would lead the other way.
- `what`: true if it asks for the behaviour in the preference, not only something near it.
- `when`: true if it also covers the situation the preference is about: it names that situation, or it is plainly
  general. False if it was said about a clearly different or narrower situation.
Judge the developer's meaning, not matching words. Statements may be in any language.
If there are more than 15 for one preference, give the 15 closest.

Answer with one JSON object and nothing else. Use an empty list where there are none:

{"matches": [{"preference_id": "p1", "n": 12, "direction": "same" | "opposite", "what": true | false,
              "when": true | false, "why": "at most 15 words"}]}
