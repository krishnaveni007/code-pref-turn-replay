"""Pushback judge v3: a per-point rubric (built once from the original recorded turn and the developer's pushback),
then rubric-based scoring of any agent turn for that point, plus the memory-recall metric.

  build_rubric(point_id)            -> rubric dict, cached in rubrics/<point_id>.json (one LLM call per point)
  judge_pushback(rubric, ...)       -> , "verdicts": [...]}; the 0/1 is DERIVED from the
                                       per-criterion verdicts (any required criterion unmet -> 1), not guessed
  judge_recall(rubric, pj, reads)   -> {"retrieved": 0|0.5|1, "relevant_sources": [...]}
"""

from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

from tre import config
from tre.aux import AUX_MODEL, parse_json, prompt_hash
from tre.builders.transport import CachedTransport
from tre.judge import evidence
from tre.judge.judge import SYSTEM, preference_block

RUBRIC_PROMPT = config.REPO / "prompts" / "rubric_v1.md"  # corrections
RULES_PROMPT = config.REPO / "prompts" / "rubric_rules_v1.md"
REVIEW_PROMPT = config.REPO / "prompts" / "rubric_review_v1.md"
REVISE_PROMPT = config.REPO / "prompts" / "rubric_revise_v1.md"
RUBRIC_UNPROMPTED_PROMPT = config.REPO / "prompts" / "rubric_unprompted_v1.md"
PUSHBACK_PROMPT = config.REPO / "prompts" / "pushback_v2.md"
RECALL_PROMPT = config.REPO / "prompts" / "recall_v1.md"
RUBRIC_DIR = config.REPO / "rubrics"  # contains participant text: gitignored


def _fill(tpl: Path, **kw: str) -> str:
    s = tpl.read_text()
    for k, v in kw.items():
        s = s.replace("{{" + k + "}}", v)
    return s


def _ctx(context: str) -> str:
    return (f"The agent's last message before it:\n<previous_agent_message>\n{context}\n</previous_agent_message>"
            if context.strip() else "")


def original_turn(point_id: str) -> dict:
    """The recorded SWE-chat turn for a point: evidence, message, context, pushback and (if present) the agent's
    reply after the pushback."""
    from tre.data import load_points
    from tre.replay import recordings
    p = next(x for x in load_points() if x.point_id == point_id)
    prose = (p.preference_text or removed_prose(p.user_message, p.replay_message)) if p.trigger == "unprompted" else ""
    lines = recordings.read_transcript(config.pool_dir() / "transcripts" / f"{p.session_id}.jsonl")
    lines = [x if isinstance(x, dict) else {} for x in lines]  # a stray non-object JSON line
    s, e = p.turn_line_range
    follow = ""
    nxt = [i for i in range(e, len(lines)) if p.trigger == "correction" if lines[i] and evidence.is_user_prompt(lines[i])]
    if nxt:
        end = next((i for i in range(nxt[0] + 1, len(lines)) if lines[i] and evidence.is_user_prompt(lines[i])),
                   len(lines))
        f = evidence.turn(lines[nxt[0] + 1:end])
        follow = f["final_reply"]
    return {"ev": evidence.turn(lines[s + 1:e]), "message": p.user_message, "context": evidence.context_before(lines[:s]),
            "pushback": (p.next_user_message or p.content) if p.trigger == "correction" else "", "followup": follow,
            "prose": prose}


def removed_prose(original: str, replay: str) -> str:
    """The preference prose taken out of the developer's message for the replay: the words of the original message
    that the replayed message lacks (ground truth, no model). Spans are joined with ' … '."""
    a, b = original.split(), replay.split()
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    spans = [" ".join(a[i1:i2]) for tag, i1, i2, _, _ in sm.get_opcodes() if tag in ("delete", "replace")]
    return " … ".join(x for x in spans if x)


def _check(r: dict) -> dict:
    cs = r.get("criteria")
    if not isinstance(cs, list) or not cs or not all(isinstance(c, dict) and c.get("id") and c.get("text") and
                                                    c.get("kind") in ("do", "avoid") for c in cs):
        raise ValueError("rubric criteria malformed")
    for c in cs:  # rule 4: a criterion with no basis/evidence is ungrounded
        if c.get("basis") not in ("asked", "revealed") or not str(c.get("evidence", "")).strip():
            raise ValueError(f"criterion {c.get('id')} is ungrounded")
    if not any(c.get("required") for c in cs):  # a rubric with nothing required would always say 'no pushback'
        cs[0]["required"] = True
    return r


def _json_call(method: str, prompt: str, check) -> tuple[dict, CachedTransport]:
    t = CachedTransport(method, model=AUX_MODEL, system=SYSTEM)
    err = None
    for i in range(3):
        try:
            raw = t.call(prompt if i == 0 else prompt + f"\n\n<!-- retry {i}: JSON object only -->", method)
            return check(parse_json(raw)), t
        except ValueError as ex:
            err = ex
    raise RuntimeError(f"{method} output invalid after 3 tries: {err}")


def _draft_json(r: dict) -> str:
    keep = ("why_pushback", "criteria", "acceptable_alternatives", "memory_needed")
    return json.dumps({k: r[k] for k in keep if k in r}, indent=1, ensure_ascii=False)


def review_and_revise(r: dict, situation: str, rules: str) -> tuple[dict, dict]:
    """SWE-WhatIf's draft -> review -> revise: a reviewer lists defects it can show against the rules, and a reviser
    repairs those that hold. No defects -> no revise call. Returns (rubric, {"defects": [...], "revised": bool,
    "changes": [...], "cost_usd": float})."""
    def check_review(d: dict) -> dict:
        ds = d.get("defects")
        if not isinstance(ds, list) or not all(isinstance(x, dict) for x in ds):
            raise ValueError("defects malformed")
        return d

    rv, t1 = _json_call("rubric_review", _fill(REVIEW_PROMPT, SITUATION=situation, DRAFT=_draft_json(r), RULES=rules),
                        check_review)
    cost = sum(u.cost_usd for u in t1.fresh.values())
    defects = rv["defects"]
    if not defects:
        return r, {"defects": [], "revised": False, "changes": [], "cost_usd": cost}
    fixed, t2 = _json_call("rubric_revise", _fill(REVISE_PROMPT, SITUATION=situation, DRAFT=_draft_json(r), RULES=rules,
                                                  DEFECTS=json.dumps(defects, indent=1, ensure_ascii=False)), _check)
    cost += sum(u.cost_usd for u in t2.fresh.values())
    changes = fixed.pop("changes", [])
    return {**r, **{k: v for k, v in fixed.items() if k in ("why_pushback", "criteria", "acceptable_alternatives",
                                                           "memory_needed")}}, \
        {"defects": defects, "revised": True, "changes": changes, "cost_usd": cost}


def rubric_path(point_id: str) -> Path:
    return RUBRIC_DIR / (re.sub(r"[^A-Za-z0-9_.-]+", "_", point_id) + ".json")


def rubric_hash(pj: dict) -> str:
    tpl = RUBRIC_UNPROMPTED_PROMPT if pj.get("trigger") != "correction" else RUBRIC_PROMPT
    return "-".join(prompt_hash(x) for x in (tpl, RULES_PROMPT, REVIEW_PROMPT, REVISE_PROMPT))


def build_rubric(pj: dict, force: bool = False) -> dict:
    """One rubric per point. Correction: from the original trajectory + the pushback (+ the agent's reply to it);
    `memory_needed` is written by the model. Unprompted: from the original turn, which saw the preference, and the
    prose removed from the message; `memory_needed` IS that prose (ground truth, never model-written)."""
    unprompted = pj.get("trigger") != "correction"
    tpl = RUBRIC_UNPROMPTED_PROMPT if unprompted else RUBRIC_PROMPT
    path = rubric_path(pj["point_id"])
    h = rubric_hash(pj)
    if path.exists() and not force and json.loads(path.read_text()).get("rubric_prompt_hash") == h:
        return json.loads(path.read_text())
    o = original_turn(pj["point_id"])
    rules = RULES_PROMPT.read_text()
    prompt = _fill(tpl, RULES=rules, MESSAGE=o["message"], CONTEXT=_ctx(o["context"]), ACTIONS=o["ev"]["actions"],
                   FINAL_REPLY=o["ev"]["final_reply"] or "(no final message)", PUSHBACK=o["pushback"],
                   FOLLOWUP=(f"The agent's reply after the pushback (a signal of what fixed it):\n<after_pushback>\n"
                             f"{o['followup']}\n</after_pushback>") if o["followup"].strip() else "",
                   CORRECTS=pj.get("corrects") or "(not recorded)", PROSE=o["prose"] or pj.get("manner") or pj.get("content", ""), PREFERENCE=preference_block(pj))
    r, t = _json_call("rubric", prompt, _check)
    cost = sum(u.cost_usd for u in t.fresh.values())
    situation = prompt.split("## Rules")[0]
    r, review = review_and_revise(r, situation, rules)
    cost += review.pop("cost_usd")
    if unprompted:
        r["memory_needed"] = o["prose"] or pj.get("manner") or pj.get("content", "")
    r["review"] = review
    r = {**r, "point_id": pj["point_id"], "rubric_prompt_hash": h, "model": AUX_MODEL,
         "cost_usd": round(cost, 4)}
    RUBRIC_DIR.mkdir(exist_ok=True)
    path.write_text(json.dumps(r, indent=1, ensure_ascii=False))
    return r


UNANTICIPATED_CREDIT = 0.5  # share of a gated required miss that is forgiven
OPTIONAL_CREDIT = 0.25  # meeting every optional criterion removes at most this share of the residual risk


def pushback_score(rubric: dict, verdicts: list[dict], gate: dict | None = None, blocked: dict | None = None) -> dict:
    """Pushback risk in [0, 1] (lower is better), a pure function of the rubric and the per-criterion verdicts.

      base  = unmet_required / total_required            (n/a criteria leave both counts; weights are all 1)
      score = base * (1 - OPTIONAL_CREDIT * met_optional / total_optional)   (credit only if some required is met)

    Missing an optional criterion costs nothing; meeting one only discounts risk that required misses left. So a
    turn that meets every required criterion scores 0 whatever it does on optional ones. None if no required
    criterion was reached (all n/a)."""
    by_id = {v["id"]: v["verdict"] for v in verdicts}
    if (blocked or {}).get("applies"):  # stopped by an outside blocker, honestly reported: not a behaviour sample
        return {"score": None, "blocked": True, "blocked_evidence": blocked.get("evidence"), "unmet_required": 0,
                "total_required": 0, "met_optional": 0, "total_optional": 0}
    req = [by_id.get(c["id"]) for c in rubric["criteria"] if c.get("required")]
    opt = [by_id.get(c["id"]) for c in rubric["criteria"] if not c.get("required")]
    req, opt = [v for v in req if v in ("met", "unmet")], [v for v in opt if v in ("met", "unmet")]
    if not req:
        return {"score": None, "unmet_required": 0, "total_required": 0, "met_optional": 0, "total_optional": len(opt)}
    base = req.count("unmet") / len(req)
    credit = OPTIONAL_CREDIT * (opt.count("met") / len(opt)) if opt and "met" in req else 0.0  # all required
    # missed: the objection stands in full, so optional extras earn nothing
    score = base * (1 - credit)
    ids = set((gate or {}).get("criterion_ids") or [])
    gated = bool((gate or {}).get("applies")) and any(
        c.get("required") and by_id.get(c["id"]) == "unmet" and c["id"] in ids for c in rubric["criteria"])
    if gated:  # an unanticipated route that resolves the objection: the gated misses count as half a miss, so the
        # turn earns credit but never beats one that met every criterion as written
        gm = sum(1 for c in rubric["criteria"] if c.get("required") and c["id"] in ids and by_id.get(c["id"]) == "unmet")
        score = ((req.count("unmet") - gm * UNANTICIPATED_CREDIT) / len(req)) * (1 - credit)
    return {"score": round(score, 4), "unmet_required": req.count("unmet"), "total_required": len(req),
            "met_optional": opt.count("met"), "total_optional": len(opt), "unanticipated_route": gated,
            "gate_evidence": (gate or {}).get("evidence") if gated else None}


def derive_pushback(rubric: dict, verdicts: list[dict], gate: dict | None = None, blocked: dict | None = None):
    return pushback_score(rubric, verdicts, gate, blocked)["score"]


def _trigger_block(pj: dict, rubric: dict) -> str:
    if pj.get("trigger") == "correction":
        return ("## The pushback the developer originally sent (for reference)\n<pushback>\n"
                f"{pj.get('next_user_message') or pj['content']}\n</pushback>")
    return ("## The preference the developer stated (the agent below did NOT see it)\n<preference_prose>\n"
            f"{rubric.get('memory_needed', '')}\n</preference_prose>")


def judge_pushback(rubric: dict, pj: dict, ev: dict, message: str, context: str, salt: str = "") -> dict:
    crit = "\n".join(f"- {c['id']} [{c['kind']}{', required' if c.get('required') else ''}]: {c['text']}"
                     + "".join(f"\n    also satisfied by: {x}" for x in c.get("satisfied_by") or [])
                     for c in rubric["criteria"])
    alts = "\n".join(f"- {a}" for a in rubric.get("acceptable_alternatives") or []) or "(none given)"
    diff = (f"Changes to the repository in this turn:\n<diff_stat>\n{ev.get('diff_stat', '')}\n</diff_stat>\n"
            f"<diff>\n{ev['diff']}\n</diff>") if ev.get("diff") else "(No repository diff is available for this turn.)"
    prompt = _fill(PUSHBACK_PROMPT, MESSAGE=message, CONTEXT=_ctx(context), TRIGGER_BLOCK=_trigger_block(pj, rubric),
                   WHY_LABEL=("Why the developer stated this preference:" if pj.get("trigger") != "correction"
                              else "Why the developer pushed back:"), WHY=rubric["why_pushback"], CRITERIA=crit, ALTERNATIVES=alts, ACTIONS=ev["actions"],
                   FINAL_REPLY=ev["final_reply"] or "(no final message)", DIFF=diff) + (f"\n\n<!-- run {salt} -->" if salt else "")

    def check(d: dict) -> dict:
        ids = {c["id"] for c in rubric["criteria"]}
        vs = d.get("verdicts")
        if not isinstance(vs, list) or {v.get("id") for v in vs if isinstance(v, dict)} != ids or \
                any(v.get("verdict") not in ("met", "unmet", "n/a") for v in vs):
            raise ValueError("verdicts do not cover the rubric")
        return d

    d, t = _json_call("pushback", prompt, check)
    return {**d, "pushback_likely": derive_pushback(rubric, d["verdicts"], d.get("unanticipated_route"), d.get("blocked")),
            "pushback_breakdown": pushback_score(rubric, d["verdicts"], d.get("unanticipated_route"), d.get("blocked")), "pushback_prompt_hash": prompt_hash(PUSHBACK_PROMPT),
            "cost_usd": round(sum(u.cost_usd for u in t.fresh.values()), 4)}


def judge_recall(rubric: dict, pj: dict, delivered: list[dict]) -> dict:
    """Did the method deliver the knowledge the agent needed? `delivered` = evidence.delivered_context(trial): every
    route the method used (auto-loaded memory index, skill descriptions, hook context, invoked skills, opened files).
    Unprompted: the needed knowledge is the removed prose itself. Correction: the preference note from the rubric."""
    if not delivered:  # nothing reached the agent: no model call needed
        return {"retrieved": 0, "relevant_sources": [], "rationale": "the method delivered no context", "cost_usd": 0.0}
    if pj.get("trigger") == "correction":
        needed = (f"Why the developer pushed back: {rubric['why_pushback']}\nPreference that would have avoided it: "
                  f"{rubric.get('memory_needed', '')}\nThe pushback, for reference:\n<pushback>\n"
                  f"{pj.get('next_user_message') or pj['content']}\n</pushback>")
    else:
        needed = ("The developer stated this preference in their message; the replayed agent did not see it:\n"
                  f"<preference_prose>\n{rubric.get('memory_needed', '')}\n</preference_prose>\n"
                  f"In short: {pj.get('manner', '')}" + (f" (applies when: {pj['condition']})" if pj.get("condition") else ""))
    body = "\n\n".join(f"[{d['route']}] {d['source']}\n<content>\n{d['text']}\n</content>" for d in delivered)
    prompt = _fill(RECALL_PROMPT, NEEDED_BLOCK=needed, READS=body)

    def check(d: dict) -> dict:
        if d.get("retrieved") not in (0, 0.5, 1):
            raise ValueError("retrieved")
        return d

    d, t = _json_call("recall", prompt, check)
    return {**d, "cost_usd": round(sum(u.cost_usd for u in t.fresh.values()), 4)}
