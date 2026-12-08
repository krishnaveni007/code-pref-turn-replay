# `ours_conf`: preference memory with confidence tiers

Date: 2026-12-08. This describes the condition as implemented in this repo. It follows
`preference_confidence_spec.md` (2026-12-08); Section 8 lists where the implementation differs from that spec.

`ours_conf` is a new condition next to `ours`. It uses the same input, the same Sonnet labels and the same memory
layout as `ours`. Only one thing changes: how a user's labelled statements decide which side a note carries and
whether the note is applied directly, applied with its basis stated, or not loaded. `ours` is unchanged.

## 1. Files

| file | role |
|---|---|
| `src/tre/builders/ours_conf.py` | the builder (`OursConf`, method `ours_conf`, version 1) |
| `src/tre/builders/confidence_format.py` | scoring (`sequence`, `p_hat`, `score`) and note rendering (`render`) |
| `src/tre/builders/confidence_table.csv` | population confidence, 49 sides, full precision |
| `scripts/confidence_table.py` | recomputes the table from `statement_labels.csv`; `--check` compares with the repo |
| `tests/test_confidence.py` | tests on synthetic records |

Edits to existing files: `src/tre/cli.py` (the condition is registered and its messages are labelled like
`ours`) and `src/tre/judge/judge.py` (`memory_loaded` treats it like `ours`). `memory_format.py`, `ours.py` and
`ours_pool.py` are not touched.

## 2. Terms

- **Statement**: a user message that says how the agent should work, with its labels.
- **Label**: `(phase, object, dimension, side)`.
- **Cell**: `(phase, dimension)`. Objects are not used for scoring.
- **Record**: one label of one earlier message of the user, as the builder holds it.
- **Sequence of a cell**: the user's records in the cell before the replay point, ordered by
  `(time, turn_number)`, at most one per message (the first label of that message in the cell). Messages from
  earlier turns of the current session are included.
- Labels with dimension or side `other` are dropped, as in `ours`. `Specific rule` is handled separately (Section 6).

## 3. Population confidence `conf(cell, s)`

Computed once, offline, on the 280 training users of `statements_v5_2026-12-02`. For a user with sequence
`x_1 … x_m` in cell `c`:

```
N_u(c, s) = #{ i < m : x_i == s }
K_u(c, s) = #{ i < m : x_i == s and x_{i+1} == s }
conf(c, s) = mean over users with N_u(c, s) >= 1 of  K_u(c, s) / N_u(c, s)
```

It estimates how likely a user who has just stated `s` is to state `s` again the next time the cell comes up.
A side is kept only if its cell has at least 20 statements and at least 5 users have `N_u >= 1`. That gives
49 sides: 18 high (>= 0.80), 11 medium, 20 low. `AI attribution` has no side in the table.

To regenerate or verify:

```
uv run python scripts/confidence_table.py path/to/statement_labels.csv          # writes the csv
uv run python scripts/confidence_table.py path/to/statement_labels.csv --check  # compares, exit 1 if different
```

## 4. Per-user confidence and tier

For a cell with sequence of length `n`, and each side `s` in it that has a `conf`:

```
k      = number of records in the sequence with side s
p_hat  = (ALPHA * conf(cell, s) + k) / (ALPHA + n),   ALPHA = 3
```

The cell's side is the one with the highest `p_hat`. If two are equal, the more recently stated one wins.
The side's tier decides the note:

| tier | p_hat | note |
|---|---|---|
| high | >= 0.80 | installed. "Apply it directly, without asking or announcing it." |
| medium | 0.65 to < 0.80 | installed. "Apply it, and say in one sentence in your reply that you did so because they asked before, so they can correct it." |
| low | < 0.65 | written to `not_installed/`, not loaded |

**Latest side without a `conf`.** If the side the user stated most recently in the cell is not in the table, the
cell is installed as medium with that latest side, and `p_hat` is not computed. This is the rule `ours` uses for
cells outside its table, without the promotion after two consistent records. Such cells are counted in
`n_no_conf`. If the latest side is in the table, sides without a `conf` still count in `n` but cannot be chosen.

The tier is computed when the memory is built. The memory of a point is built from everything before that
point, including earlier turns of the same session, so this equals computing it at the step.

Worked example, `action implementation / Ordering / tests before implementation`, `conf = 0.585`:

| sequence | n | k | p_hat | tier |
|---|---|---|---|---|
| stated once | 1 | 1 | 0.689 | medium |
| stated five times, nothing else | 5 | 5 | 0.844 | high |
| stated twice, "in parallel" twice | 4 | 2 | 0.536 | low |

## 5. What the agent sees

Same two layers as `ours`, in Claude Code's auto-memory format.

`memory/MEMORY.md` (loaded automatically): phase headings, one line per installed note.

```
- [Ordering](action-implementation--ordering.md) — before deciding whether to do things one at a time or in parallel, and whether tests come first · medium: tests before implementation
```

`memory/<phase>--<dimension>.md` (read by the agent when it opens it): the side with its codebook definition,
the rule sentence from the latest statement of that side if the labeller wrote one, then

```
**Why:** The developer stated this 2 times, most recently on 2026-08-22: "<quote of the latest statement>"

**How to apply:** <the tier's instruction>
```

No number is shown to the agent. `n`, `k`, `conf`, `p_hat`, the tier and the latest side of every scored cell are
in `meta.json` under `confidence_cells`; `meta.json` is not copied into the container. Low cells are written
to `not_installed/` with their numbers and full history; that folder is not copied either.

## 6. Specific rule

Unchanged from `ours`: one note per phase that lists the user's project rules, installed with the medium
instruction. It is not scored.

## 7. Running it

```
uv run replay build --condition ours_conf --points <point id>
uv run replay run   --condition ours_conf --shard 0/2 --attempts 1
```

`--condition all` still means the seven main conditions and does not include `ours_conf`. The Sonnet labels
are shared with `ours` (`cache/ours_labels/<user>.jsonl`), so a user already labelled costs nothing more. The
memory cache key includes the table's hash and ALPHA, so changing either rebuilds the memory.

## 8. Differences from `preference_confidence_spec.md`

1. **Table precision.** The spec prints `conf` to two decimals. With rounded values, 8 combinations of
   (side, n, k) with n <= 8 land in a different tier than with exact values. Example: decision / Autonomy / ask,
   stated once, is 0.651 (medium) with the exact 0.5347 and 0.6475 (low) with 0.53. The builder uses the exact
   values. Rounded to two decimals, the csv equals the spec's table in every row (value, users, pairs, class).
2. **Missing `conf`.** The spec treats it as low. Here the cell is installed as medium with the latest side
   (Section 4). Decision of 2026-12-08.
3. **Phase matching** is done by the layout, as in `ours`: notes are grouped under phase headings and each has a
   trigger line. Nothing filters notes by the phase of the current step at run time.
4. **Low entries** are not loaded. The spec's open option of loading them as a hint is not implemented.
5. **Note wording.** The note keeps the `ours` layout (frontmatter, side, **Why**, **How to apply**) with the
   spec's evidence line, not the bracketed block in the spec's example.

## 9. Differences from `ours`

| | `ours` | `ours_conf` |
|---|---|---|
| class comes from | the cell, across users | `p_hat`: population confidence of the side plus the user's own history |
| side used | the latest stated | the highest `p_hat` |
| names | stable / neutral / unstable | high / medium / low |
| promotion | neutral becomes stable after 2 consistent records | none; history enters through `p_hat` |
| several labels of one message in a cell | all counted | first one counted |
| evidence in the note | latest record (stable) or full history (neutral) | count, date of the latest, latest quote |

## 10. Checks done (2026-12-08)

- **Table.** Recomputed from `statement_labels.csv` with the spec's reference code: 49 sides, all equal to the
  spec's table at two decimals. Only `split == train` rows are read.
- **ALPHA.** The spec's five-fold cross-validation reproduces: minimum at ALPHA = 3, log-loss 0.3687 over 1,933
  predictions; 2 to 4 are equivalent.
- **Side choice.** Same cross-validation, cells where every stated side has a `conf` (1,807 predictions): the
  highest-`p_hat` side equals the user's next side in 84% of cases, the latest side in 82%. Where the two rules
  pick different sides (133 cases): 55% against 35%.
- **First statement.** Sides whose `conf` is low but whose `p_hat` after one statement is medium: predicted
  0.68, observed 0.70 (57 cases). Medium to high after one statement: predicted 0.82, observed 0.77 (26 cases).
- **Real points.** The rules were applied to all 159 eval points with the pool's labels (no model calls); every
  `p_hat`, `n` and `k` matched a separate computation. Installed notes: 2,211 (944 high, 1,267 medium) against
  2,231 under the `ours` rules (1,014 stable, 1,217 neutral); 167 cells low and not installed against 147
  unstable; 362 cells used the missing-`conf` rule; 119 of 159 points have a different set of installed notes.
  These counts include Specific rule notes.
- **Tests.** `tests/test_confidence.py`, 9 tests, pass.

Not done: `ours_conf` has not been built with the Sonnet labels (no label cache on this machine) and no trial
has been run with it. The counts above come from the pool's labels and will differ somewhat with Sonnet's.
