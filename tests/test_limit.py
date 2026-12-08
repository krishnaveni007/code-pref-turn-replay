import json
from datetime import datetime, timezone

from tre import aux, limit


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()


def test_reset_at_parses_claude_code_message():
    now = ts("2026-12-07T23:13:00")
    assert limit.reset_at("You've hit your session limit · resets 12:50am (UTC)", now) == ts("2026-12-08T00:50:00")
    assert limit.reset_at("You've hit your session limit · resets 2:50pm (UTC)", now) == ts("2026-12-08T14:50:00")
    assert limit.reset_at("limit reached · resets 11pm (UTC)", ts("2026-12-07T20:00:00")) == ts("2026-12-07T23:00:00")
    assert limit.reset_at("something else", now) is None
    assert limit.is_limit("You've hit your session limit · resets 2:50pm (UTC)")
    assert not limit.is_limit("rate of change exceeded")


def test_trial_limit_message(tmp_path):
    (tmp_path / "agent").mkdir()
    f = tmp_path / "agent" / "claude-code.txt"
    f.write_text(json.dumps({"type": "result", "is_error": True, "api_error_status": 429,
                             "result": "You've hit your session limit · resets 2:50pm (UTC)"}) + "\n")
    assert "session limit" in limit.trial_limit_message(tmp_path)
    f.write_text(json.dumps({"type": "result", "is_error": True, "result": "No conversation found"}) + "\n")
    assert limit.trial_limit_message(tmp_path) is None


def test_hit_then_wait_and_aux_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(limit, "STATE", tmp_path / "until")
    monkeypatch.setattr(limit, "FALLBACK_S", 0.2)
    monkeypatch.setattr(limit, "MARGIN_S", 0)
    calls = []

    def fake(prompt, system, timeout, model):
        calls.append(1)
        if len(calls) == 1:
            raise aux.UsageLimit("You've hit your limit")  # no reset time: fallback pause
        return "ok", aux.Usage()

    monkeypatch.setattr(aux, "_call_text", fake)
    assert aux.call_text("p")[0] == "ok"
    assert len(calls) == 2 and (tmp_path / "until").exists()
