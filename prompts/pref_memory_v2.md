You are sorting notes about a developer. Decide how each note relates to one moment in a coding session.

## The developer's message at this moment
<message>
{{MESSAGE}}
</message>

{{CONTEXT}}

## The memory needed at this moment
What an agent would have had to know about this developer, in two parts: what they want, and when it applies.
{{PREFERENCES}}

## The notes
{{UNITS}}

## Your task
Put each note in one group:
- `needed`: it is about the same choice as a memory needed, and following it would lead to what that memory asks for.
  Also give `preference_id`, and two checks:
    - `what`: true if the note states the behaviour wanted; false if it only comes near it or states part of it.
    - `when`: true if a reader would know the note applies at this moment: it names this kind of situation, or it is
      general enough to plainly include it. False if it is limited to a different situation, or to when the developer
      asks for it.
- `opposite`: it is about the same choice as a memory needed, it applies at this moment, and an agent that followed it
  would break that memory. Give `preference_id`. A note limited to another situation or kind of work is not opposite.
  Neither is a note that is only near the topic. If you are unsure, it is not opposite.
- `applies`: not about a memory needed, but a careful agent should still follow it while answering this message.
- `unrelated`: everything else, including notes that are true of this developer but have no bearing on this message.
One note can hold several points. If it is about more than one memory needed, list it once for each of them, with the
same `n`, and check `what` and `when` for that memory alone. A note listed as needed or opposite is never also `applies`.
Judge only what a note says. Ignore labels, counts, dates and confidence words in it. Notes may be in any language.

List only the notes that are not `unrelated`. Answer with one JSON object and nothing else:

{"n_notes": <how many notes you were given>,
 "notes": [{"n": 3, "group": "needed" | "opposite" | "applies", "preference_id": "p1 (needed and opposite only)",
            "what": true | false, "when": true | false, "why": "at most 15 words"}]}
