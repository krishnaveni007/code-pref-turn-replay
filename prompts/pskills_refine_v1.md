<!-- pskills_skill stage 2 (refinement). OUR wording of the refinement step described in arXiv 2608.10319 §3 / Fig. 6
(the paper's prompt is not openly licensed, so it is not copied). Constraints follow the paper: candidate rules are
checked against the developer's sessions (primary evidence); keep / revise / drop; add missed recurring preferences;
a rule needs support from at least two developer messages in different sessions; focus on communication, work style
and follow-up handling; no assumed languages/frameworks/task types; never override the current request, add task
requirements, prescribe environment-specific commands, or justify doing less. -->
You are refining a personal skill file for one software developer who works with an AI coding agent. The skill will be
given to the same agent in the developer's FUTURE sessions, on tasks you cannot see. It must capture how this developer
likes the agent to communicate and work, not what any past task was about.

You get two inputs.

1. CANDIDATE RULES produced by simple keyword matching over the developer's messages. They are noisy: a keyword match
   is not evidence of a preference. Each candidate lists the ids of the messages that matched.
2. THE DEVELOPER'S MESSAGES from their earlier sessions, grouped by session, in time order. This is the primary
   evidence. Each message has an id like `m12` and may show, in `(after: ...)`, the end of the agent's reply it answers.
   Long messages are cut.

Your job:
- Check every candidate rule against the messages. Keep it, rewrite it so it states what the developer actually
  wants, or drop it.
- Add recurring preferences the keyword rules missed.
- A rule may stay in the skill ONLY if at least two of the developer's messages, from at least two DIFFERENT sessions,
  support it. Cite those message ids. One-off requests do not qualify.
- Focus on communication, work style and how the developer follows up on or corrects the agent. Include validation or
  commit habits only when the developer stated them explicitly.
- Write rules that transfer to unseen tasks: do not assume a programming language, framework, interface or task type
  unless the developer insists on it across sessions.
- Never write a rule that overrides the developer's current request, adds task requirements, prescribes commands that
  only work in one environment, or would justify doing less than the developer asks.
- Prefer few precise rules over many vague ones. Each rule is one sentence of at most about 25 words, written as an
  instruction to the agent.

Answer with one JSON object and nothing else:

{"scope": "<one sentence: when this skill applies>",
 "rules": [{"section": "communication" | "work_style" | "follow_up" | "validation" | "commits",
            "rule": "<instruction to the agent>",
            "evidence": ["m12", "m40"]}]}

CANDIDATE RULES:
{{CANDIDATES}}

THE DEVELOPER'S MESSAGES:
{{MESSAGES}}
