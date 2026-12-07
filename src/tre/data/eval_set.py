"""Eval-set membership rules (Gate 0 decisions). A point is in the eval set when it has no exclusion reason.

v1: drop statements on repos not reachable anonymously (52)               -> 277
v2: drop unprompted points whose sanitized message is not `ok`            -> 187
v3: drop points whose replay class is `blocked`                           -> 181
v4: drop points the Gate 0 spot-check found blocked (MANUAL_EXCLUDE)      -> 180
v5: drop points whose removed preference is visible in the replay context -> 179
v6: drop points whose turn depends on what the sandbox cannot reproduce (DEGRADED: a new package install offline,
    files outside the repo, the user's ~/.claude) (Gate 2 decision, 2026-12-02)
"""

from __future__ import annotations

DEGRADED = ("pkg_install", "abs_outside", "claude_home")

MANUAL_EXCLUDE: dict[str, str] = {
    "swechat::019e6252-572e-7c62-a9ae-4b7341b06e3b::t3":
        "spot-check 2026-12-02: turn creates a PR and polls its reactions; a stub cannot reproduce it",
    "swechat::6a706fa3-4ed9-4098-bdb4-3aa3a2bf639d::t10":
        "Gate 1 2026-12-02: the user's retries just before the replay message state the removed preference, "
        "and they are in the agent's visible context",
}


def exclusion_reasons(p: dict) -> list[str]:
    why = []
    if not p["repo_reachable"]:
        why.append("unreachable_repo")
    if p["trigger"] == "unprompted" and p["sanitize_status"] != "ok":
        why.append(f"sanitize_{p['sanitize_status']}")
    if p["replay_class"] == "blocked":
        why.append("replay_blocked")
    deg = [c for c in DEGRADED if c in (p.get("replay_reasons") or ())]
    if deg:
        why.append("degraded_replay: " + "+".join(deg))
    if p["point_id"] in MANUAL_EXCLUDE:
        why.append("manual: " + MANUAL_EXCLUDE[p["point_id"]])
    return why
