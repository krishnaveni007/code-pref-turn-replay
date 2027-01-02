"""`replay`: build, run, judge and track the turn-replay eval (Phase 6).

  replay build  --condition C [--shard 0/2] [--subset pilot] [--points ID ...]     tasks + memory, no agent run
  replay run    --condition C [--shard 0/2] [--subset pilot] [--attempts N] [--concurrency K] [--points ...]
  replay resume (same arguments as run: runs only the missing attempts)
  replay judge  [JOB_DIR ...]            judge finished trials not judged yet (default: every job under jobs/eval)
  replay status [--shard 0/2]            per condition: points, ok / unjudged / error / na attempts
  replay report [--shard ...] [--out reports/eval]   mean ± 95% CI per condition, paired vs none, breakdowns, costs
  replay ledger update | view [--csv F] | merge A.sqlite B.sqlite --out M.sqlite
  replay report --ledger ledger/merged.sqlite                    combined report after `ledger merge`
  replay ping   --model M                one small Claude Code tool-use turn on the host: checks key and route
  replay pref build|freeze|pack|unpack|verify|judge|report     preference-only eval (docs/PREF_EVAL.md)
  replay smoke                           2 points x none, 1 attempt (checks a fresh setup end to end)

Every run: tasks are built if missing; memory is built per user in time order (incremental learners); the
test-time step (TellOnce pick, Mem0 search) runs; each (point, attempt) is one Harbor job under jobs/eval/
named <condition>__<task slug>__a<k>; the judge scores it on the host; the ledger is updated. `cc_native` points
without a memory store get blank (na) ledger cells. Runner name: TRE_RUNNER (default $USER).

--model M (default sonnet-5.5) picks the model in Claude Code (tre.actors). It also writes the memory and makes the
test-time picks; the judge is always Sonnet 5.5. Each model has its own memory, and other models than Sonnet their own
jobs dir and ledger: jobs/eval_<M>/, ledger/ledger.<M>.sqlite. --points-file F restricts to the point_ids in F (one per line).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from tre import actors, aux, config, ledger, limit
from tre.data import history_before, load_points, load_statements, load_turns, select
from tre.data.shard import shard as shard_points
from tre.judge.run import judge_trial
from tre.tasks import make_task, slug

# TRE_JOBS_ROOT: a separate jobs dir (e.g. jobs/eval_rerun) so a re-run never renames or overwrites finished trials
JOBS = Path(os.environ["TRE_JOBS_ROOT"]) if os.environ.get("TRE_JOBS_ROOT") else config.REPO / "jobs" / "eval"
ACTOR = actors.ACTORS[actors.DEFAULT]  # set by --model, with JOBS and LEDGER (use_actor)
LEDGER = ledger.LEDGER
CONDITIONS = ("none", "cc_native", "ours", "ours_pool", "ours_conf", "ours_conf_inject", "pskills_skill",
              "tellonce_select", "tellonce_mem", "pskills_mem", "ours_conf_inline", "inline_noconf", "inline_nophase", "inline_notes", "stickypref_memory_note", "inline_plus", "oracle_prose", "oracle_codebook", "oracle_note", "oracle_relabel", "oracle_relabel_note", "oracle_retrieval", "oracle_retrieval_gen", "oracle_retrieval_exact", "oracle_retrieval_exact_gen", "ablate_note", "ablate_statement", "liveasset", "mem0")
MAIN = ("none", "cc_native", "ours", "pskills_skill", "tellonce_select", "mem0")  # `--condition all` (liveasset dropped 2026-12-28)
PILOT_USER = "dspurkayastha"


def _builders():
    from tre.builders.cc_native import CCNative
    from tre.builders.inline_plus import InlinePlus
    from tre.builders.liveasset import LiveAsset
    from tre.builders.mem0 import Mem0
    from tre.builders.memory_note import StickyPrefMemoryNote
    from tre.builders.mem0 import prepare_trial as mem0_trial
    from tre.builders.memory_wrap import (
        InlineNoConf,
        InlineNoPhase,
        InlineNotes,
        OursConfInline,
        PSkillsMem,
        TellOnceMem,
    )
    from tre.builders.oracle import (
        AblateNote,
        AblateStatement,
        OracleCodebook,
        OracleNote,
        OracleProse,
        OracleRelabel,
        OracleRelabelNote,
        OracleRetrieval,
        OracleRetrievalExact,
        OracleRetrievalExactGen,
        OracleRetrievalGen,
    )
    from tre.builders.ours import Ours
    from tre.builders.ours_conf import OursConf
    from tre.builders.ours_conf_inject import OursConfInject
    from tre.builders.ours_conf_inject import prepare_trial as inject_trial
    from tre.builders.ours_pool import OursPool
    from tre.builders.pskills import PSkills
    from tre.builders.tellonce import TellOnce
    from tre.builders.tellonce import prepare_trial as tellonce_trial
    return ({"ours": Ours, "ours_pool": OursPool, "ours_conf": OursConf, "ours_conf_inject": OursConfInject,
             "cc_native": CCNative,
             "pskills_skill": PSkills,
             "tellonce_select": TellOnce, "tellonce_mem": TellOnceMem, "pskills_mem": PSkillsMem, "ours_conf_inline": OursConfInline, "inline_noconf": InlineNoConf, "inline_nophase": InlineNoPhase, "inline_notes": InlineNotes, "stickypref_memory_note": StickyPrefMemoryNote, "inline_plus": InlinePlus, "oracle_prose": OracleProse, "oracle_codebook": OracleCodebook, "oracle_note": OracleNote, "oracle_relabel": OracleRelabel, "oracle_relabel_note": OracleRelabelNote, "oracle_retrieval": OracleRetrieval, "oracle_retrieval_gen": OracleRetrievalGen, "oracle_retrieval_exact": OracleRetrievalExact, "oracle_retrieval_exact_gen": OracleRetrievalExactGen, "ablate_note": AblateNote, "ablate_statement": AblateStatement, "liveasset": LiveAsset, "mem0": Mem0},
            {"tellonce_select": tellonce_trial, "mem0": mem0_trial, "ours_conf_inject": inject_trial})


def use_actor(key: str) -> None:
    global ACTOR, JOBS, LEDGER
    ACTOR = actors.ACTORS[key]
    JOBS, LEDGER = actors.scoped(JOBS, key), actors.scoped(LEDGER, key)
    aux.use_method_model(ACTOR)


def points(a) -> list:
    pts = list(select(load_points()))
    if getattr(a, "points_file", None):
        want = list(dict.fromkeys(Path(a.points_file).read_text().split()))
        if missing := set(want) - {p.point_id for p in pts}:
            raise SystemExit(f"{a.points_file}: {len(missing)} ids are not in the eval set, e.g. {sorted(missing)[0]}")
        pts = [p for p in pts if p.point_id in set(want)]
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        pts = shard_points(pts, k, n)
    if a.subset == "pilot":
        pts = [p for p in pts if p.user_id == PILOT_USER]
    if a.points:
        pts = [p for p in pts if p.point_id in set(a.points)]
    return sorted(pts, key=lambda p: (p.user_id, p.turn_time))


def ensure_task(p) -> Path:
    t = config.REPO / "tasks" / slug(p)
    if not (t / "task.toml").exists():
        r = make_task(p, config.REPO / "tasks")
        if r["status"] != "built":
            raise RuntimeError(f"task {slug(p)}: {r['reason']}")
    return t


def build(cond: str, pts: list, workers: int = 1) -> dict:
    """Condition dirs per point, built per user in time order (incremental learners advance by cutoff). Users are
    independent, so `workers` > 1 builds several users at once (each user's points stay sequential)."""
    if cond == "none":
        return {p.point_id: None for p in pts}
    if cond == "liveasset" and ACTOR.route != "anthropic":
        raise SystemExit("liveasset runs on Sonnet 5.5 only (its hooks call the model inside the container)")
    builders, prepare = _builders()
    from tre.builders.base import build_cached
    st, out = load_statements(), {}
    by_user = defaultdict(list)
    for p in pts:
        by_user[p.user_id].append(p)

    def one_user(user: str, ps: list) -> dict:
        res = {}
        turns = load_turns([user])
        if cond in ("ours", "ours_conf", "ours_conf_inject", "ours_conf_inline", "inline_noconf", "inline_nophase", "inline_notes", "stickypref_memory_note", "inline_plus", "oracle_retrieval", "oracle_retrieval_gen", "oracle_retrieval_exact", "oracle_retrieval_exact_gen", "ablate_note", "ablate_statement"):  # label every earlier message once per user (cached)
            from tre.builders.ours_label import label, messages
            label(user, messages([t for t in turns if t.timestamp < max(p.turn_time for p in ps)]))
        for p in sorted(ps, key=lambda p: p.turn_time):
            if cond == "cc_native" and not p.cc_native_covered:
                res[p.point_id] = "na"
                continue
            h = history_before(p, st, turns)
            d, meta = build_cached(builders[cond](), p, h)
            if cond in prepare:
                d = prepare[cond](p, h, d)
            res[p.point_id] = d
            print(json.dumps({"build": cond, "model": aux.method_model(), "point": p.run_key, "cache": meta.get("cache"), "dir": str(d)}),
                  flush=True)
        return res

    errors = {}
    with ThreadPoolExecutor(max(1, workers)) as ex:
        futs = {u: ex.submit(one_user, u, ps) for u, ps in by_user.items()}
        for u, f in futs.items():
            try:
                out.update(f.result())
            except Exception as e:  # noqa: BLE001 - one user's failure must not stop the others; reported
                errors[u] = repr(e)[:300]
                print(json.dumps({"build": cond, "user": u, "error": errors[u]}), flush=True)
    for p in pts:  # points of a failed user: no condition dir, so no trial (shown by `replay status`)
        out.setdefault(p.point_id, "failed")
    return out


def done_attempts(cond: str, p) -> list[int]:
    """Attempts of (condition, point) with a finished, non-error trial."""
    out = []
    for j in JOBS.glob(f"{cond}__{slug(p)}__a*"):
        for r in j.glob("*/result.json"):
            if not json.loads(r.read_text()).get("exception_info"):
                out.append(int(j.name.rsplit("__a", 1)[1]))
    return sorted(set(out))


def run_one(cond: str, p, cond_dir, attempt: int, judge: bool = True) -> str:
    task = ensure_task(p)
    job = f"{cond}__{slug(p)}__a{attempt}"
    extra = ["--ak", f"condition_dir={cond_dir}"] if cond_dir else []
    env = {**os.environ, "TRE_JOBS_DIR": str(JOBS), "TRE_ACTOR_MODEL": ACTOR.harbor_model}
    claude_account = ACTOR.route == "anthropic"  # the usage-limit pause is about that account only
    log = JOBS / "_logs" / f"{job}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(limit_retries := 12):  # a trial refused by the account's usage limit waits for the reset, reruns
        if claude_account:
            limit.wait()
        if (JOBS / job).exists():  # a crashed earlier attempt with this index: keep it aside, out of the ledger
            (JOBS / job).rename(JOBS / f"_failed_{job}_{os.getpid()}_{int(time.time())}")
            ledger.drop_job(job, LEDGER)
        with open(log, "w") as f:
            subprocess.run([str(config.REPO / "scripts" / "run_harbor.sh"), str(task), cond, *extra, "--job-name",
                            job], stdout=f, stderr=subprocess.STDOUT, env=env, check=False)
        msgs = [m for t in (JOBS / job).glob("*") if (t / "result.json").exists()
                and json.loads((t / "result.json").read_text()).get("exception_info")
                and (m := limit.trial_limit_message(t))]
        if not msgs or not claude_account:
            break
        limit.hit(msgs[0])
    else:
        print(json.dumps({"job": job, "usage_limit": f"still limited after {limit_retries} pauses"}), flush=True)
    for t in sorted(p for p in (JOBS / job).glob("*") if judge and (p / "result.json").exists()):
        try:
            print(json.dumps(judge_trial(t)), flush=True)
        except Exception as ex:  # noqa: BLE001 - the ledger shows it as unjudged; `replay judge` retries
            print(json.dumps({"job": job, "judge_error": repr(ex)[:300]}), flush=True)
    try:
        ledger.update([JOBS / job], path=LEDGER)
    except Exception as ex:  # noqa: BLE001 - the trial and its judgment are on disk; `replay ledger update` redoes it
        print(json.dumps({"job": job, "ledger_error": repr(ex)[:300]}), flush=True)
    return job


def cmd_run(a) -> None:
    pts = points(a)
    conds = a.condition
    for cond in conds:
        dirs = build(cond, pts, a.build_workers)
        todo = []
        for p in pts:
            if dirs[p.point_id] == "failed":
                continue
            if dirs[p.point_id] == "na":
                ledger.add_na(p.point_id, cond, "no memory store before the point", a.shard or "", LEDGER)
                continue
            have = done_attempts(cond, p)
            nxt = [k for k in range(1, a.attempts + 1) if k not in have]
            todo += [(cond, p, dirs[p.point_id], k) for k in nxt]
        ok_tasks = set()  # build tasks one at a time first (points of a repo share one cached clone); skip failures
        for p in dict.fromkeys(x[1] for x in todo):
            try:
                ensure_task(p)
                ok_tasks.add(p.point_id)
            except Exception as ex:  # noqa: BLE001 - one point's task must not stop the run; shown in the log
                print(json.dumps({"condition": cond, "point": p.point_id, "task_error": repr(ex)[:300]}), flush=True)
        todo = [x for x in todo if x[1].point_id in ok_tasks]
        if getattr(a, "order", None):
            rank = {pid: i for i, pid in enumerate(Path(a.order).read_text().split())}
            todo.sort(key=lambda x: rank.get(x[1].point_id, len(rank)))
        print(json.dumps({"condition": cond, "points": len(pts), "trials_to_run": len(todo)}), flush=True)
        with ThreadPoolExecutor(a.concurrency) as ex:
            for job in ex.map(lambda x: run_one(*x, judge=not getattr(a, "no_judge", False)), todo):
                print(json.dumps({"finished": job}), flush=True)


def cmd_build(a) -> None:
    pts = points(a)
    for p in pts:
        ensure_task(p)
    for cond in a.condition:
        build(cond, pts, a.build_workers)


def cmd_judge(a) -> None:
    roots = [Path(x) for x in a.jobs] or sorted(JOBS.glob("*__a*"))
    for root in roots:
        for t in sorted(x for x in root.glob("*") if (x / "result.json").exists()):
            print(json.dumps(judge_trial(t)), flush=True)
        ledger.update([root], path=LEDGER)


def _frame(a) -> pd.DataFrame:
    df = ledger.load(Path(a.ledger)) if getattr(a, "ledger", None) else ledger.load(LEDGER)
    if a.shard or a.points_file or a.points or a.subset:
        ids = {p.point_id for p in points(a)}
        df = df[df.point_id.isin(ids)]
    return df


def cmd_status(a) -> None:
    df = _frame(a).drop_duplicates("trial_id")
    print(f"{ACTOR.label}: {a.ledger or LEDGER}")
    if not len(df):
        print("ledger empty")
        return
    t = df.pivot_table(index="condition", columns="status", values="trial_id", aggfunc="count", fill_value=0)
    t["points"] = df.groupby("condition").point_id.nunique()
    judged = df[df.status.isin(["ok", "na"])].groupby("condition").point_id.nunique()
    n = len(points(a))
    t["done"] = [f"{judged.get(c, 0)}/{n}" for c in t.index]  # judged at least once; na = judge found it not scoreable
    print(t.to_string())


def _ci(x: np.ndarray, n: int = 2000, seed: int = 0) -> tuple[float, float]:
    if len(x) < 2:
        return (float("nan"), float("nan"))
    r = np.random.default_rng(seed)
    m = [r.choice(x, len(x)).mean() for _ in range(n)]
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def report(df: pd.DataFrame) -> dict:
    pts = {p.point_id: p for p in load_points()}
    ok = df[(df.status == "ok") & (df.metric == "adheres")]
    per = ok.groupby(["condition", "point_id"]).value.mean().reset_index()
    out = {"conditions": {}}
    base = per[per.condition == "none"].set_index("point_id").value
    for cond, g in per.groupby("condition"):
        x = g.value.to_numpy()
        lo, hi = _ci(x)
        na = df[(df.condition == cond) & (df.metric == "adheres") & (df.status == "na")].point_id.nunique()
        row = {"n_points": len(g), "n_points_not_exercised": int(na), "adheres_mean": round(float(x.mean()), 3),
               "ci95": [round(lo, 3), round(hi, 3)]}
        if cond != "none":
            paired = g.set_index("point_id").value.align(base, join="inner")
            d = (paired[0] - paired[1]).to_numpy()
            if len(d):
                plo, phi = _ci(d)
                row["vs_none"] = {"n_points": len(d), "diff_mean": round(float(d.mean()), 3),
                                  "ci95": [round(plo, 3), round(phi, 3)]}
        for dim, f in (("trigger", lambda p: p.trigger), ("history_level", lambda p: p.history_level),
                       ("agent", lambda p: p.agent), ("replay_class", lambda p: p.replay_class),
                       ("phase", lambda p: p.labels.items[0].phase if p.labels.items else ""),
                       ("dimension", lambda p: p.labels.items[0].dimension if p.labels.items else "")):
            keys = g.point_id.map(lambda i, f=f: f(pts[i]) if i in pts else "?")
            row[f"by_{dim}"] = {str(k): round(float(v), 3) for k, v in g.groupby(keys).value.mean().items()}
        trials = df[(df.condition == cond)].drop_duplicates("trial_id")
        learn = trials.drop_duplicates("build_key").cost_learning.fillna(0).sum()
        row["cost"] = {"trials": int(trials.trial_id.nunique()),
                       "actor_usd": round(float(trials.cost_actor.fillna(0).sum()), 2),
                       "test_time_aux_usd": round(float(trials.cost_aux.fillna(0).sum()), 2),
                       "judge_usd": round(float(trials.cost_judge.fillna(0).sum()), 2),
                       "learning_usd_upper_bound": round(float(learn), 2)}
        pb = df[(df.status == "ok") & (df.metric == "pushback_likely")].groupby(["condition", "point_id"]).value.mean()
        if cond in pb.index.get_level_values(0):
            mine = pb.loc[cond]
            row["pushback_n_points"] = int(len(mine))
            plo_, phi_ = _ci(mine.to_numpy())
            row["pushback_ci95"] = [round(plo_, 3), round(phi_, 3)]
            if cond != "none" and "none" in pb.index.get_level_values(0):
                a_, b_ = mine.align(pb.loc["none"], join="inner")
                d = (a_ - b_).to_numpy()
                if len(d):
                    plo, phi = _ci(d)
                    row["pushback_vs_none"] = {"n_points": len(d), "diff_mean": round(float(d.mean()), 3),
                                               "ci95": [round(plo, 3), round(phi, 3)]}
        for m in ("pushback_likely", "over_applied", "exercised", "memory_loaded", "n_revisions", "memory_recall"):
            v = df[(df.condition == cond) & (df.metric == m) & (df.status == "ok")].value
            if len(v):
                row[f"{m}_mean"] = round(float(v.mean()), 3)
        out["conditions"][cond] = row
    return out


def cmd_report(a) -> None:
    r = report(_frame(a))
    out = Path(a.out) if ACTOR.key == actors.DEFAULT else Path(a.out) / ACTOR.key
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps({"actor_model": ACTOR.harbor_model, **r}, indent=1))
    lines = ["| condition | points | adheres | 95% CI | vs none (paired) | pushback (lower is better) | "
             "pushback vs none (paired) | cost actor+aux+judge |", "|---|---|---|---|---|---|---|---|"]
    fmt = lambda vs: f"{vs['diff_mean']:+} {vs['ci95']} (n={vs['n_points']})" if vs else ""  # noqa: E731
    for c, row in r["conditions"].items():
        if row["n_points"] < 5:  # single-point checks (pilot conditions) are in report.json only
            continue
        cost = row["cost"]
        total = cost["actor_usd"] + cost["test_time_aux_usd"] + cost["judge_usd"]
        pb = f"{row.get('pushback_likely_mean', '')} (n={row.get('pushback_n_points', 0)})"
        lines.append(f"| {c} | {row['n_points']} | {row['adheres_mean']} | {row['ci95']} | {fmt(row.get('vs_none'))} | "
                     f"{pb} | {fmt(row.get('pushback_vs_none'))} | ${total:.2f} |")
    (out / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def cmd_ledger(a) -> None:
    if a.action == "update":
        print(ledger.update([JOBS], a.shard or "", LEDGER), "rows")
    elif a.action == "view":
        pts = load_points()
        labels = pd.DataFrame([{"point_id": p.point_id, "user_id": p.user_id, "agent": p.agent, "trigger": p.trigger,
                                "history_level": p.history_level,
                                "phase": p.labels.items[0].phase if p.labels.items else "",
                                "dimension": p.labels.items[0].dimension if p.labels.items else "",
                                "side": p.labels.items[0].side if p.labels.items else ""} for p in pts])
        w = ledger.view(ledger.load(LEDGER), labels)
        if a.csv:
            w.to_csv(a.csv, index=False)
        print(w.to_string(max_rows=40, max_cols=12))
    elif a.action == "merge":
        print(json.dumps(ledger.merge([Path(x) for x in a.inputs],
                                      actors.scoped(Path(a.out), ACTOR.key)), indent=1))


def cmd_ping(a) -> None:
    """One Claude Code turn on the host with the actor's model and auth: a Bash call and a reply, no participant text.
    GPT / Gemini: also whether a container reaches the proxy. Exits 1 if any of it fails."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
    model, usage = ACTOR.harbor_model.split("/", 1)[1], None
    with tempfile.TemporaryDirectory(prefix="tre_ping_") as d, contextlib.ExitStack() as stack:
        if ACTOR.route == "anthropic":
            if not (tok := config.secret("CLAUDE_CODE_OAUTH_TOKEN")):
                raise SystemExit("CLAUDE_CODE_OAUTH_TOKEN not set (env or .env)")
            env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
        else:
            from tre.harbor_agent import _proxy_usage
            from tre.proxy.server import provider, serve
            log = Path(d) / "usage.jsonl"
            url, tok = stack.enter_context(serve(provider(ACTOR), ACTOR.price, log))
            env |= {"ANTHROPIC_BASE_URL": url, "ANTHROPIC_AUTH_TOKEN": tok, "ANTHROPIC_API_KEY": "",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": model, "CLAUDE_CODE_SUBAGENT_MODEL": model}
        (Path(d) / "work").mkdir()
        (Path(d) / "work" / "code.txt").write_text("heron-4417\n")
        env |= {"CLAUDE_CONFIG_DIR": f"{d}/cfg", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        r = subprocess.run([os.environ.get("TRE_CLAUDE_BIN", "claude"), "-p", "--model", model, "--tools", "Bash",
                            "--allowedTools", "Bash(cat code.txt)", "--strict-mcp-config", "--no-session-persistence",
                            "--output-format", "json"],
                           input="Run `cat code.txt` with the Bash tool, then reply with the file's contents only.",
                           capture_output=True, text=True, cwd=f"{d}/work", env=env, timeout=300)
        try:
            res = json.loads(r.stdout)
        except json.JSONDecodeError:
            res = {}
        ok = r.returncode == 0 and not res.get("is_error") and "heron-4417" in str(res.get("result"))
        docker = None
        if ACTOR.route != "anthropic":
            usage = _proxy_usage(log)
            docker = _ping_container(Path(d) / "check.jsonl")
            ok = ok and docker in ("ok", "not checked: base image not built")
        cost = usage["cost_usd"] if usage else res.get("total_cost_usd")
    print(json.dumps({"model": ACTOR.harbor_model, "ok": ok, "reply": str(res.get("result") or r.stderr)[:500],
                      "turns": res.get("num_turns"), "cost_usd": cost,
                      **({"container_to_proxy": docker} if docker else {}),
                      "context_window": [u.get("contextWindow") for u in (res.get("modelUsage") or {}).values()]}))
    if not ok:
        raise SystemExit(1)


def _ping_container(log: Path) -> str:
    from tre.proxy.server import container_check, provider
    images = ("turn-replay-eval:cc2.1.273-tc5", "turn-replay-eval:cc2.1.273-tc4")
    image = next((i for i in images if not subprocess.run(["docker", "image", "inspect", i],
                                                          capture_output=True).returncode), None)
    if not image:
        return "not checked: base image not built"
    return container_check(provider(ACTOR), ACTOR.price, log, image) or "ok"


def cmd_smoke(a) -> None:
    pts = [p for p in select(load_points()) if p.agent == "Claude Code"]
    pts = sorted(pts, key=lambda p: len(p.replay_message or ""))[:2]
    a.points, a.condition, a.attempts, a.shard, a.subset = [p.point_id for p in pts], ["none"], 1, None, None
    a.points_file = a.ledger = None
    a.build_workers = 1
    cmd_run(a)
    cmd_status(a)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="replay", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    def model(p):
        p.add_argument("--model", choices=list(actors.ACTORS), default=actors.DEFAULT,
                       help="model in Claude Code; also writes the memory (default %(default)s)")

    def sel(p, cond=True):
        if cond:
            p.add_argument("--condition", action="append", required=True, choices=(*CONDITIONS, "all"),
                           help="repeatable; `all` = the six main conditions: " + " ".join(MAIN))
        p.add_argument("--shard", help="k/n, e.g. 0/2")
        p.add_argument("--subset", choices=["pilot"])
        p.add_argument("--points", nargs="*", default=[])
        p.add_argument("--points-file", help="file of point_ids, one per line")

    for name in ("run", "resume"):
        p = sp.add_parser(name)
        sel(p)
        model(p)
        p.add_argument("--attempts", type=int, default=1)
        p.add_argument("--concurrency", type=int, default=2)
        p.add_argument("--order", help="file of point_ids, one per line: trials run in this order (default: user, time)")
        p.add_argument("--build-workers", type=int, default=1, help="users built in parallel (learning)")
        p.add_argument("--no-judge", action="store_true",
                       help="run the agent only; trials stay `unjudged` until `replay judge`")
    p = sp.add_parser("build")
    sel(p)
    model(p)
    p.add_argument("--build-workers", type=int, default=1, help="users built in parallel (learning)")
    p = sp.add_parser("judge")
    model(p)
    p.add_argument("jobs", nargs="*")
    p = sp.add_parser("status")
    sel(p, cond=False)
    model(p)
    p.add_argument("--ledger", help="ledger SQLite to read (default ledger/ledger.sqlite; e.g. ledger/merged.sqlite)")
    p = sp.add_parser("report")
    sel(p, cond=False)
    model(p)
    p.add_argument("--ledger", help="ledger SQLite to read (default ledger/ledger.sqlite; e.g. ledger/merged.sqlite)")
    p.add_argument("--out", default=str(config.REPORTS / "eval"))
    p = sp.add_parser("ledger")
    model(p)
    p.add_argument("action", choices=["update", "view", "merge"])
    p.add_argument("inputs", nargs="*")
    p.add_argument("--out", default=str(config.REPO / "ledger" / "merged.sqlite"))
    p.add_argument("--csv")
    p.add_argument("--shard")
    model(sp.add_parser("ping"))
    p = sp.add_parser("smoke")
    model(p)
    p.add_argument("--concurrency", type=int, default=2)
    from tre.prefeval import cli as pref
    pref.add_parser(sp, model)
    a = ap.parse_args(argv)
    use_actor(getattr(a, "model", actors.DEFAULT))
    if getattr(a, "condition", None):
        a.condition = list(dict.fromkeys(c for x in a.condition for c in (MAIN if x == "all" else (x,))))
    {"run": cmd_run, "resume": cmd_run, "build": cmd_build, "judge": cmd_judge, "status": cmd_status,
     "report": cmd_report, "ledger": cmd_ledger, "smoke": cmd_smoke, "ping": cmd_ping, "pref": pref.run}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])
