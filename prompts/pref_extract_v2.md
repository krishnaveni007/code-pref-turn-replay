You are reading one real moment in a coding session. Your job is to find the working preferences the developer
expressed in one message, in plain language, and to separate them from everything else in that message.

A PREFERENCE is how this developer wants an agent to work or communicate. It would still make sense as advice for a
different task with the same developer ("run nothing on the pull request without asking", "keep replies short").
An instruction about HOW to go about the work counts as a preference even when it is said about the current item: plan or
investigate first, ask before acting, use several agents, skip the ceremony, work on a branch, keep it short.
It is NOT:
- `task`: a request, feature, bug report, correction of a wrong result, or design detail of the thing being built;
- `fact`: information about the project, the environment or what happened;
- `question`: something the developer asks to learn the answer.
A taste about the product (how the UI should look, what the API should do) is a preference only if the developer says
it as a general taste that would carry to other work, not just as a fix for this item.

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

## Your task
1. Go through the source text and split it into its parts. Give each part's type: preference, task, fact or question.
2. For each preference write:
   - `memory_needed`: the memory that would have made this message unnecessary: one or two sentences another agent could
     read before ANY turn with this developer. Say what they want and when it applies. Use their meaning, no more:
     do not widen it, do not narrow it to this task (if it was said about one kind of output, name that kind), and do not add
     reasons they did not give. Do not name this task's files, features or tools unless the preference is about them.
   - `what` and `when`: the same memory in two parts: the behaviour wanted, and the situation it applies to ("always" if
     the developer set no limit). A stored memory counts as complete only if it holds both, so add nothing here that
     is not in `memory_needed`.
   - `quote`: the developer's exact words that show it, copied character for character from the source text.
   - `strength`: "stated" if the words say it directly; "implied" if it only follows from what they objected to.
   - `needed_because`: {{NEEDED}}
   - `testable`: "yes" if any agent answering the message above must follow or break this preference in its own turn;
     "if_reached" if some reasonable turns would reach the situation and others would not (for example it is about how
     to make changes, and an agent might make changes or only answer); "no" if no reasonable turn would reach it, if it
     only says how to do the NEXT step, or if it depends on something first said in the source text (such as a goal
     set there). Think about all reasonable turns, not only the recorded one. Say why in `testable_why`.
3. Do not invent a preference. If the source text only asks for a task change or asks a question, return an empty
   `preferences` list and say so in `none_reason`. Do not merge two different preferences into one memory, and do not
   list the same preference twice.

Answer with one JSON object and nothing else:

{"parts": [{"quote": "...", "type": "preference" | "task" | "fact" | "question"}],
 "preferences": [{"id": "p1", "memory_needed": "...", "what": "...", "when": "...", "quote": "...",
                  "strength": "stated" | "implied",
                  "needed_because": "...", "testable": "yes" | "if_reached" | "no", "testable_why": "..."}],
 "none_reason": ""}
