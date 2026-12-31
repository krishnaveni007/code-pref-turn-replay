1. Only the preference. An agent that had read only the memory and the message must be able to meet the
   criterion. If it would also need a detail of the fix, the design, or what the developer said later, leave that out.
   The criterion must not reach further than the memory: if the memory is about one kind of output or situation, so is the
   criterion, and `applies_when` says so.
2. Not the task. Finishing the request, getting the answer right, honesty and code quality are never criteria, even when
   the recorded turn failed at them.
3. Decides the question. If every criterion of a preference is met, the developer would have no reason to say it; if
   one is unmet, they would. Leave out anything nice to have, and any criterion that
   could only be unmet when another one already is.
4. Direction. A turn that already follows the preference must pass, however it does so. Describe the behaviour the
   developer wants, not the recorded agent's particular mistake or its file, command or section names.
5. Any reasonable route. Do not require one method unless the developer named that method. Proposing the behaviour the
   developer wants and waiting for a go-ahead counts as meeting the criterion. An open question that leaves the
   developer to state the preference does not, because they would still have to say it.
6. Observable. A grader can decide it from the turn's actions, changes and final reply alone.
7. One behaviour per criterion, in one sentence. State an `avoid` criterion as the bad behaviour that must not appear.
8. When it applies. If a reasonable turn might never reach the situation, name the situation in `applies_when`, so that
   turn is marked not testable instead of met or unmet. Otherwise write "always". Never write a situation that an agent
   can create by simply ignoring the preference.
9. No invented numbers. Use a limit only if the developer gave one.
