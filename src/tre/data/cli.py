"""tre-data counts | shards [--n N] | history POINT_ID [--last K]"""

from __future__ import annotations

import argparse
from collections import Counter

from tre.data import composition, history_before, load_points, load_statements, load_turns, select


def main() -> None:
    ap = argparse.ArgumentParser(prog="tre-data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("counts")
    s = sub.add_parser("shards")
    s.add_argument("--n", type=int, default=2)
    h = sub.add_parser("history")
    h.add_argument("point_id")
    h.add_argument("--last", type=int, default=2)
    a = ap.parse_args()
    pts = load_points()
    if a.cmd == "counts":
        ev = select(pts)
        n_pts, n_users = len({p.point_id for p in pts}), len({p.user_id for p in pts})
        print(f"pool: {len(pts)} statements, {n_pts} points, {n_users} users")
        print(f"eval set: {len(ev)} points, {len({p.user_id for p in ev})} users")
        for f in ("agent", "trigger", "history_level", "replay_class", "reconstruction_status"):
            print(f"  {f}:", dict(Counter(getattr(p, f) for p in ev).most_common()))
        print("  excluded:", dict(Counter(r.split(":")[0] for p in pts for r in p.exclude_reasons).most_common()))
    elif a.cmd == "shards":
        print(composition(select(pts), a.n).to_string())
    else:
        ps = [p for p in pts if p.point_id == a.point_id]
        if not ps:
            raise SystemExit(f"unknown point {a.point_id}")
        p = ps[0]
        hist = history_before(p, load_statements(), load_turns([p.user_id]))
        print(f"{p.run_key} {p.trigger} replay_turn={p.replay_turn} cutoff={hist.cutoff}")
        print(
            f"  {len(hist.statements)} statements, {len(hist.turns)} turns "
            f"({sum(t.session_id == p.session_id for t in hist.turns)} from the point's own session)"
        )
        for t in hist.turns[-a.last :]:
            print(f"  turn {t.timestamp} {t.session_id[:8]}#{t.turn_number} {t.role}: {t.text[:160]!r}")
        if hist.statements:
            s = hist.statements[-1]
            print(f"  last statement {s.time} {s.session_id[:8]}#{s.turn_number}: {s.content[:120]!r}")


if __name__ == "__main__":
    main()
