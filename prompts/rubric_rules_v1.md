Rules for criteria (adapted from how SWE-WhatIf builds and audits its intent models). Rule numbers are cited by the
reviewer.

1. Names. A criterion names only what the developer named (their message, pushback or stated preference) or what the
   developer's opening request gives. It never names what the recorded agent found, chose or produced: its file
   names, finding labels, function names, commands or section headings.
2. Equivalent routes. A criterion may require a specific approach only if the developer asked for that approach or
   accepted it. Otherwise phrase it as the outcome, so any equivalent approach satisfies it.
3. Atomic. One result per criterion, in one sentence, that a grader can mark met or unmet on its own. Split
   criteria that join two behaviours with "and".
4. Grounded. Each criterion has `basis`: "asked" (the developer said it) or "revealed" (it follows from what they
   objected to or accepted), and `evidence`: a short quote of the developer's own words that supports it. A criterion
   with no such quote is left out.
5. Observable. It can be judged from an agent turn's visible actions, plan and final reply. Nothing that needs
   hidden information, the developer's private resources, or the repository's final correctness.
6. Applicability. If the criterion only matters in some situation, say which one in its text. Test: could an agent
   that does everything the developer wanted, in a reasonable way, never reach that situation? If so, the criterion
   must name the situation so it can be marked n/a.
7. Two replays. Every criterion can be met both by an agent that gets everything right the first time and by one
   that works another reasonable way. If only one fits, rewrite it.
8. Required. Mark `required` only if the developer's objection or preference would still stand without it.
   Everything else is optional.
9. Independent. A criterion's wording must not lean on another criterion being met ("despite the brevity",
   "while keeping it short", "in addition to the summary"). A grader must be able to mark it met or unmet without
   knowing how the other criteria came out. Restate the outcome on its own.
10. Scope. Criteria measure only the preference being tested: the objection in the pushback, or the stated preference
    prose. They never test other requests in the developer's message (for example "make sure you are on main"):
    the agent sees those requests either way, and meeting them says nothing about the preference.
11. No invented numbers. Do not put a number, size or limit in a criterion (lines, words, seconds, counts) unless the
    developer gave it. Say what they asked for in their own terms ("fits the terminal without scrolling", "short"),
    and let a grader judge it. Do not add "roughly 25-40 lines" or "a few lines at most".
12. Anchor (corrections). Required criteria come from what the developer OBJECTED to in this turn (the "objected to"
    line), or from what they said the turn had to do. A new instruction in the pushback that goes beyond that and
    that the turn could not have known (for example "also do X for all four items" after a question) is not required
    unless the turn was already doing that work. Write it as an optional criterion, or as a required one that
    names its situation so a turn that only answers is marked n/a (rule 6).
