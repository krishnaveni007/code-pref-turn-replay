"""Population confidence table for `ours_conf` (docs/OURS_CONF.md §3), at full precision.

  uv run python scripts/confidence_table.py path/to/statement_labels.csv [--check]

Reads the labels of `statements_v5_2026-12-02`, training users only, and writes
src/tre/builders/confidence_table.csv (class, confidence, phase, dimension, side, users, pairs). `--check` writes
nothing and exits 1 if the file in the repo differs. The original spec prints the same table rounded to two
decimals; the rounded values move a tier in a few small histories, so the builder reads this file.
"""
import collections
import csv
import io
import statistics as st
import sys
from pathlib import Path

OUT = Path(__file__).parents[1] / "src/tre/builders/confidence_table.csv"
OUT_DIM = OUT.with_name("confidence_table_dim.csv")  # `--by-dimension`: phases merged (phase column empty)
MIN_CELL, MIN_USERS = 20, 5


def load_sequences(labels_csv: str, split: str = "train", phases: bool = True):
    with open(labels_csv, newline="") as f:
        rows = [r for r in csv.DictReader(f)
                if r["split"] == split and r["dimension"] not in ("Specific rule", "other")
                and r["side"] not in ("other", "as stated", "")]
    if not phases:
        for r in rows:
            r["stage"] = ""
    rows.sort(key=lambda r: (r["statement_id"], int(r["label_index"])))
    seen, seqs, cell_count = set(), collections.defaultdict(list), collections.Counter()
    for r in rows:
        key = (r["statement_id"], r["stage"], r["dimension"])
        if key in seen:  # one side per statement per cell
            continue
        seen.add(key)
        cell_count[(r["stage"], r["dimension"])] += 1
        seqs[(r["user_id"], r["stage"], r["dimension"])].append((r["time"], int(r["turn_number"]), r["side"]))
    for q in seqs.values():
        q.sort()
    return seqs, cell_count


def table(labels_csv: str, phases: bool = True) -> str:
    seqs, cell_count = load_sequences(labels_csv, phases=phases)
    per, pairs = collections.defaultdict(list), collections.Counter()
    for (_, stage, dim), q in seqs.items():
        for side in {x[2] for x in q}:
            n = k = 0
            for i in range(len(q) - 1):
                if q[i][2] == side:
                    n += 1
                    k += q[i + 1][2] == side
            if n:
                per[(stage, dim, side)].append(k / n)
                pairs[(stage, dim, side)] += n
    rows = [(st.mean(v), key, len(v), pairs[key]) for key, v in per.items()
            if cell_count[key[:2]] >= MIN_CELL and len(v) >= MIN_USERS]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["class", "confidence", "phase", "dimension", "side", "users", "pairs"])
    for c, key, users, n in sorted(rows, key=lambda r: (-r[0], r[1])):
        w.writerow(["high" if c >= 0.8 else "medium" if c >= 0.65 else "low", f"{c:.6f}", *key, users, n])
    return buf.getvalue()


if __name__ == "__main__":
    phases = "--by-dimension" not in sys.argv
    OUT = OUT if phases else OUT_DIM
    text = table(sys.argv[1], phases)
    if "--check" in sys.argv:
        same = OUT.exists() and OUT.read_text() == text
        print("table matches" if same else f"table differs from {OUT}")
        sys.exit(0 if same else 1)
    OUT.write_text(text)
    print(f"{OUT}: {len(text.splitlines()) - 1} sides")
