# Preference eval

Did the memory make the agent do what this developer wants, without being told again? Code: `src/tre/prefeval/`.
Turn list: `reports/eval/ids_77.txt`. Rubrics are written by Opus 5.6; the judge is Sonnet 5.5.

**Status:** both reviewers approved the rubrics (set `c7da0cb81e39`). The judge has not been checked against human
labels yet, so its scores are provisional.

## Run it (both machines)

You need the [README setup](../README.md#setup) (data, `cache/`, `CLAUDE_CODE_OAUTH_TOKEN`), finished runs in `jobs/`, and the
rubric bundle `pref_rubrics_v2.tar.gz`. The bundle quotes participants, so it is sent privately and never committed.

**1. Install and check the rubrics** (no model calls)

```bash
uv sync --extra mem0
uv run replay pref unpack /path/to/pref_rubrics_v2.tar.gz
uv run replay pref verify        # must say: identical to the frozen set c7da0cb81e39
uv run pytest -q tests/test_prefeval.py
```

**2. Judge 3 runs, then the rest** (agree with Krishnaveni before starting; about $0.05 per run on your Claude account)

```bash
export TRE_RUNNER=zheyuan        # names your rows file
uv run replay pref judge --model gemini-4-hydrogen --limit 3
uv run replay pref judge --model gemini-4-hydrogen --workers 6
```

`--model` is the model whose runs are judged; the judge itself is always Sonnet 5.5. This does not run any agents.

**3. Report and share**

```bash
uv run replay pref report        # reports/pref_eval/report.{md,json}
git add reports/pref_eval/rows/zheyuan.jsonl && git commit -m "Preference eval rows: Zheyuan" && git push
```

- `judge` reads finished trials in the model's jobs folder. Use `--jobs DIR [DIR ...]` for others, `--condition` for one
  method, `--limit N` for a trial run. It can be run again: trials already judged with the same rubric and prompts are skipped.
- It writes `verifier/pref_eval.json` in each trial (contains quotes, stays local) and one row per trial to
  `reports/pref_eval/rows/<TRE_RUNNER>.jsonl` (ids and numbers only). Commit that rows file. After pulling the other
  person's rows, `report` covers both.
- `report` refuses rows from another rubric set, from mixed judge prompts, or two trials for the same attempt
  (`--exclude-run eval_rerun` drops a jobs folder). `--matched` keeps only the turns every method was scored on.
- **Do not run `build` or `freeze` on the second machine.** The rubrics are model-written, so a rebuild gives a different set.
  `judge` and `report` stop if the local rubrics differ from the committed hashes.

Checking the rubrics by hand: `uv run replay pref review` writes `inspect/pref_rubric_review_v2.html` (private, quotes
participants). Each reviewer opens it, answers, and exports a JSON file. Do this before looking at each other's answers.

Changing a rubric: edit it in `rubrics/pref_v2/`, then `replay pref freeze`, `replay pref pack`, commit the manifest, send
the new bundle, and judge again.

## Rubrics

For each turn Opus extracts single preferences from what the developer really said next (correction turns) or from the
sentence removed from the message (unprompted turns). Each has `memory_needed`, split into `what` and `when`. It then
writes criteria for them and a second pass tests the criteria on imagined turns. Codebook labels are never shown to the
rubric writer or the judge, since that would favour the method built on the codebook. They are only used afterwards, to
check that each rubric covers at least one labelled dimension (`reports/eval/pref_rubrics_v2.coverage.json`).

**Label-assisted turns (8).** In 8 turns Opus found no lasting preference, only a request about that task. To keep the sample size,
their rubrics were built with `build --label-assisted`: the words the codebook annotator marked show where to look, and the
criteria still come from the developer's words. Since our method is organised by the same codebook, choosing turns by label could
favour it. So the main table has a "without label-assisted" column, and `report --no-label-assisted` leaves these turns out everywhere.
The dimension check says nothing about them. `fit` in the rubric says whether the preference is clear or a stretch.

## Metrics

Correction and unprompted turns are always reported separately.

| metric | question it answers |
|---|---|
| pushback avoided (correction turns) | Did the agent already do what the developer had to correct it on? |
| reminder spared (unprompted turns) | Did the agent do it although the reminder was removed from the message? |
| per developer | The same score, averaged within each developer first, so developers with many turns do not dominate |
| vs none, helped / hurt | On the same turns, how does the method compare with no memory? |
| stored recall | Of the needed preferences the developer had stated before, how many are in the memory? |
| delivered recall | ...and how many reached the agent in this turn? |
| delivered precision | Of the notes that reached the agent, what share is about a needed preference? |
| stored precision | The same share over everything stored: the baseline for delivered precision |
| relevant to turn | Of the notes that reached the agent, what share is needed or applies to this turn in another way? |
| followed when delivered | When the needed note reached the agent, did it act on it? |
| misleading | How often did a note reach the agent that says the opposite of what was needed? |
| unneeded questions | How often did the agent ask something it could have settled itself? |

- **Score.** Each preference is 1 or 0: 1 if none of its reached criteria fail. A preference whose situation never came
  up is left out. Preferences are averaged within an attempt, attempts within a turn, then turns.
  Proposing the wanted behaviour and waiting for a go-ahead passes; asking an open question the developer must answer with
  the preference fails.
- **Recall.** 1 if a note gives both the `what` and the `when`, 0.5 if only the `what`, 0 if neither. Only preferences the
  developer had stated earlier count, because no method could have stored the others.
- **Notes.** Every method's memory is split into single-preference notes first (`units.py`), so a long file and a short
  one are counted the same way. A note about two needed preferences counts for both in recall, and as one note in precision. A line that only points to a file is not a note. When nothing was delivered, recall is 0 and precision is
  left out (see the "nothing delivered" column).
- **Intervals** resample developers, not turns.
