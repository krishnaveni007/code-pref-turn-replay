# StickyPref-memory-note

Condition `stickypref_memory_note`, version 1 (2027-01-02). Code: `src/tre/builders/memory_note.py`.

It uses the same labelled history and the same confidence as StickyPref (`ours_conf_inline`). Only the memory text
changes. StickyPref puts every preference in `MEMORY.md`. Here `MEMORY.md` is an index that says *when* each note
matters and never *what* the developer wants, so the agent has to open the note.

## Format

`MEMORY.md` has three instructions (read the matching notes, pick the few that matter, check the work against "Done when"),
then one line per note:

```markdown
- [Autonomy](autonomy.md) — before asking the developer anything; before ending a reply with a question, a choice or an offer
- [Git rules](git-rules.md) — before any commit, branch, push or PR
```

A topic note (made-up example):

```markdown
## Before the first edit of any task, small fixes included
**Investigate and write out a plan before your first edit.** Do this by default.
Done when: your message before the first edit says what is wrong or wanted, what you will change, and why that approach. ...
What they asked for before:
- Plan the migration before changing the schema
Their words:
- 2026-03-02: "plan it first"
```

- **Topic notes:** one per codebook dimension. Phases with the same side and the same confidence share a section. The note
  says whether its sections conflict or can apply together.
- **Confidence:** high = "Do this by default", medium = "Do this unless the current request points the other way", low =
  "This may not always hold; the current request comes first". A low cell with several sides lists them all and prefers
  none.
- **Project rules:** one note per kind of work (code, UI, git, tests, ...). Rules for any point of the session go to
  `always-rules.md`. The list follows the order of the history within a phase, so across phases "newest first" is
  approximate.
- **Our wording:** the triggers, instructions and "Done when" lines are fixed tables, the same for every developer. Only
  the rules and quotes come from the developer.

## Run it

```bash
IDS=reports/eval/ids_77.txt
uv run replay build --condition stickypref_memory_note --points-file $IDS
uv run replay run   --condition stickypref_memory_note --points-file $IDS --concurrency 3 --no-judge
uv run replay pref judge --condition stickypref_memory_note
```

It reuses StickyPref's labels, so `build` makes no model calls where StickyPref was already built. It is not part of
`--condition all`.

## Status

Not evaluated on the full turn list yet: 32 of the 77 turns have been run. Results will be added once the other 45 are done.

- **12 tuning turns** (`reports/eval/ids_memory_note_tuned12.txt`): the wording was written from these, so report them
  separately.
- **20 random turns** (`reports/eval/ids_memory_note_new20.txt`): drawn from the other 65 and run with the notes frozen. The
  trigger wording was also tuned on half of the developers, and some of these turns are theirs.
- Those 32 runs were made with a script before this builder existed, under the job name `ours_conf`, and are not in
  `reports/pref_eval/rows/`. This builder reproduces their memories byte for byte.
- Four codebook sides did not occur in those memories, so their wording has never been used in a run: start right
  away, write it yourself, stacked or split pull requests, free but meaningful.
