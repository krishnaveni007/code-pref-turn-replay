"""`replay pref`: the preference eval (docs/PREF_EVAL.md).

  replay pref build     build missing rubrics (Opus), their earlier-evidence search and the codebook coverage check
  replay pref freeze    write the manifest of rubric hashes (commit it); do this once the rubrics are reviewed
  replay pref pack      make the private bundle for the other machine;  replay pref unpack FILE  installs it
  replay pref review    write the page for checking the rubrics by hand (inspect/, private)
  replay pref verify    are the local rubrics the frozen ones?
  replay pref judge     judge finished trials against the frozen rubrics (resumes; finished ones are skipped)
  replay pref report    tables from every runner's rows in reports/pref_eval/rows/
"""

from __future__ import annotations

import json
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tre import config
from tre.aux import UsageLimit
from tre.prefeval import build as bd
from tre.prefeval import coverage, evidence, report, review, share
from tre.prefeval import judge as jd
from tre.prefeval.common import MANIFEST, read_ids
from tre.prefeval.units import SUPPORTED

ROWS = config.REPO / "reports" / "pref_eval" / "rows"
COVERAGE = config.REPO / "reports" / "eval" / "pref_rubrics_v2.coverage.json"


def _points() -> dict:
    from tre.data import load_points
    return {p.point_id: p for p in load_points()}


def cmd_build(a) -> None:
    P, ids = _points(), read_ids(a.points_file)
    if missing := [i for i in ids if i not in P]:
        raise SystemExit(f"{len(missing)} turns are not in the pool, e.g. {missing[0]} (unpack the bundle first)")

    def one(i: str) -> dict:
        try:
            r = bd.load(i) if bd.path(i).exists() else None
            if r is None:
                r = bd.build(P[i])
                bd.save(r)
            if a.label_assisted and not r["criteria"]:
                r = bd.build(P[i], labelled=True) | {"none_reason": r["none_reason"]}
                bd.save(r)
            if "earlier" not in r:
                r["earlier"], c = evidence.find(P[i], [p for p in r["preferences"] if p["testable"] != "no"])
                r["cost_usd"] = round(r["cost_usd"] + c, 4)
                bd.save(r)
            cov, _ = coverage.check(P[i], r)
            print(json.dumps({"turn": i, "preferences": len(r["preferences"]), "criteria": len(r["criteria"]),
                              "covered": cov["covered_dimensions"], "cost_usd": r["cost_usd"]}), flush=True)
            return cov
        except Exception as ex:  # noqa: BLE001 - one bad turn must not stop the rest; run again to retry it
            print(json.dumps({"turn": i, "error": repr(ex)[:400]}), flush=True)
            return {"point_id": i, "error": repr(ex)[:200]}
    with ThreadPoolExecutor(a.workers) as ex:
        cov = list(ex.map(one, ids))
    COVERAGE.write_text(json.dumps(cov, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"turns": len(cov), "errors": sum("error" in c for c in cov),
                      "no_preference": sum(c.get("n_preferences") == 0 for c in cov),
                      "at_least_one_dimension_covered": sum(bool(c.get("covered_dimensions")) for c in cov)}))


def _trials(a) -> list[tuple[Path, dict]]:
    """Finished trials under the jobs folders: (trial dir, model / condition / attempt)."""
    from tre import cli
    roots = [Path(j) for j in a.jobs] or [cli.JOBS]
    out = []
    for root in roots:
        for f in sorted(root.glob("*__a*/*/result.json")):
            job = f.parents[1].name
            if job.startswith("_"):
                continue
            if not (f.parent / "config.json").exists():
                print(json.dumps({"trial": f"{root.name}/{job}", "skipped": "no config.json"}))
                continue
            res = json.loads(f.read_text())
            cfg = json.loads((f.parent / "config.json").read_text())["agent"]
            kw = cfg.get("kwargs") or {}
            if res.get("exception_info") or (a.condition and kw.get("condition") not in a.condition):
                continue
            out.append((f.parent, {"task": res["task_name"].split("/", 1)[-1], "condition": kw.get("condition") or "none",
                                   "condition_dir": kw.get("condition_dir"), "attempt": int(job.rsplit("__a", 1)[1]),
                                   "model": cfg["model_name"].split("/")[-1].split("[")[0], "run": root.name,
                                   "trial": f"{root.name}/{job}/{f.parent.name}", "sandbox": (res.get("task_checksum") or "")[:12]}))
    return out


def cmd_judge(a) -> None:
    from tre.tasks import slug as task_slug
    rset = share.require()
    ids = [i for i in share.manifest()["rubrics"] if not a.points_file or i in set(read_ids(a.points_file))]
    P, R = _points(), {i: bd.load(i) for i in ids}
    R = {i: r for i, r in R.items() if r["criteria"]}
    by_task = {task_slug(P[i]): i for i in R}
    todo, skipped = [], Counter()
    for t, m in _trials(a):
        i = by_task.get(m.pop("task"))
        if i is None:
            continue
        if m["condition"] != "none" and m["condition"] not in SUPPORTED:
            skipped[m["condition"]] += 1
            continue
        todo.append((t, m, i))
    if skipped:
        print(json.dumps({"skipped_no_unit_parser": dict(skipped)}))
    todo = todo[:a.limit] if a.limit else todo
    runner = os.environ.get("TRE_RUNNER") or os.environ.get("USER") or "runner"

    def one(x):
        t, m, i = x
        f = t / "verifier" / "pref_eval.json"
        try:
            old = json.loads(f.read_text()) if f.exists() else {}
            if old.get("rubric") == share.digest(R[i]) and old.get("judge_hashes") == jd.judge_hashes() and \
                    old.get("judge_model") == jd.JUDGE_MODEL and not a.force:
                return jd.row({**old, **m, "rubric_set": rset}, R[i])
            o = jd.judge_trial(t, R[i], m, rset)
            print(json.dumps({"trial": m["trial"], "score": o["score"], "cost_usd": o["cost_usd"]}), flush=True)
            return jd.row(o, R[i])
        except UsageLimit:
            raise
        except Exception as ex:  # noqa: BLE001 - reported; run the command again to retry
            print(json.dumps({"trial": m["trial"], "error": repr(ex)[:300]}), flush=True)
            return None
    with ThreadPoolExecutor(a.workers) as ex:
        rows = [r for r in ex.map(one, todo) if r]
    ROWS.mkdir(parents=True, exist_ok=True)
    f = ROWS / f"{runner}.jsonl"
    old = [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
    new = {r["trial"] for r in rows}
    keep = [r for r in old if r["trial"] not in new and r["rubric_set"] == rset]
    f.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in sorted(keep + rows, key=lambda r: r["trial"])))
    print(json.dumps({"judged": len(rows), "errors": len(todo) - len(rows), "rows": str(f.relative_to(config.REPO))}))


def cmd_report(a) -> None:
    share.require()
    m = share.manifest()
    rows = [json.loads(x) for f in sorted(ROWS.glob("*.jsonl")) for x in f.read_text().splitlines() if x.strip()]
    rows = [r for r in rows if r["trial"].split("/")[0] not in a.exclude_run]
    if not rows:
        raise SystemExit("no judged rows yet: run `replay pref judge`")
    rows = report.check_rows(rows, m["rubric_set"])
    R = {i: bd.load(i) for i in m["rubrics"]}
    user, assisted = {i: r["user_id"] for i, r in R.items()}, {i for i, r in R.items() if r.get("label_assisted")}
    if a.no_label_assisted:
        rows = [r for r in rows if r["point_id"] not in assisted]
    codes = {u: f"D{n:02d}" for n, u in enumerate(sorted(set(user.values())), 1)}
    tab = report.table(rows, user, a.matched, assisted)
    out = config.REPO / "reports" / "pref_eval"
    md = report.markdown(tab, codes)
    name = "report" + "_matched" * a.matched + "_core" * a.no_label_assisted
    (out / f"{name}.md").write_text(md)
    for t in tab:
        t["per_user"] = {codes[u]: v for u, v in t["per_user"].items()}
    (out / f"{name}.json").write_text(json.dumps({"rubric_set": m["rubric_set"], "rows": tab}, indent=1) + "\n")
    print(md)


def add_parser(sp, model) -> None:
    import argparse
    p = sp.add_parser("pref", help="preference-only eval", description=__doc__,
                      formatter_class=argparse.RawTextHelpFormatter)
    s = p.add_subparsers(dest="pref_cmd", required=True)
    b = s.add_parser("build")
    b.add_argument("--points-file")
    b.add_argument("--workers", type=int, default=8)
    b.add_argument("--label-assisted", action="store_true", help="also build the turns with no criteria, from the labelled words")
    s.add_parser("freeze").add_argument("--points-file")
    s.add_parser("pack").add_argument("--out", default=str(config.CACHE / "pref_rubrics_v2.tar.gz"))
    s.add_parser("unpack").add_argument("file")
    s.add_parser("verify")
    s.add_parser("review").add_argument("--out", default=str(config.REPO / "inspect" / "pref_rubric_review_v2.html"))
    j = s.add_parser("judge")
    model(j)
    j.add_argument("--jobs", nargs="*", default=[], help="jobs folders (default: the model's own)")
    j.add_argument("--condition", action="append")
    j.add_argument("--points-file")
    j.add_argument("--workers", type=int, default=6)
    j.add_argument("--limit", type=int, help="only the first N trials")
    j.add_argument("--force", action="store_true")
    r = s.add_parser("report")
    r.add_argument("--matched", action="store_true", help="only turns every method of a model was scored on")
    r.add_argument("--no-label-assisted", action="store_true", help="leave out the turns built from the labelled words")
    r.add_argument("--exclude-run", action="append", default=[], help="leave out a jobs folder, e.g. eval_rerun")


def run(a) -> None:
    c = a.pref_cmd
    if c == "build":
        cmd_build(a)
    elif c == "freeze":
        m = share.freeze(read_ids(a.points_file))
        print(json.dumps({k: m[k] for k in ("rubric_set", "n_turns", "n_with_criteria")} | {"manifest": str(MANIFEST)}))
    elif c == "pack":
        print(json.dumps(share.pack(Path(a.out).resolve())))
    elif c == "unpack":
        print(json.dumps(share.unpack(Path(a.file))))
    elif c == "review":
        print(json.dumps(review.write(Path(a.out).resolve())))
    elif c == "verify":
        bad = share.verify()
        print("\n".join(bad) or f"identical to the frozen set {share.manifest()['rubric_set']}")
        raise SystemExit(bool(bad))
    elif c == "judge":
        cmd_judge(a)
    else:
        cmd_report(a)
