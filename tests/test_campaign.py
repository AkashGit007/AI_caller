import hashlib
import hmac
import json
import time
from datetime import datetime

from app.campaign import run_once
from app.leads_db import (IST, connect, eligible_leads, import_csv, record_call_result, stats)
from app.outcomes import parse_event
from app.webhook_security import verify_signature

DAY = datetime(2026, 10, 24, 11, 0, tzinfo=IST)


def make_db(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    import_csv(conn, "data/sample_leads.csv")
    return conn


def event(conv_id, outcome=None, user_text="Yes tell me more", summary="ok"):
    results = {"outcome": {"value": outcome}} if outcome else {}
    return {"type": "post_call_transcription", "data": {
        "conversation_id": conv_id,
        "transcript": [{"role": "agent", "message": "Hello"}, {"role": "user", "message": user_text}],
        "analysis": {"transcript_summary": summary, "data_collection_results": results},
        "metadata": {"call_duration_secs": 75}}}


def test_dry_run_changes_nothing(tmp_path):
    conn = make_db(tmp_path)
    r = run_once(conn, lambda l: "x", limit=5, max_concurrent=5, dry_run=True, now=DAY)
    assert r["selected"] == 3 and len(r["started"]) == 3   # sample file has 3 leads with evidence
    assert conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 0


def test_real_run_respects_concurrency_and_marks_calling(tmp_path):
    conn = make_db(tmp_path)
    ids = iter(range(100))
    r = run_once(conn, lambda l: f"conv{next(ids)}", limit=10, max_concurrent=2, dry_run=False, now=DAY)
    assert len(r["started"]) == 2
    again = run_once(conn, lambda l: "never", limit=10, max_concurrent=2, dry_run=False, now=DAY)
    assert again["slots_free"] == 0 and again["started"] == []


def test_dialer_error_does_not_mark_lead(tmp_path):
    conn = make_db(tmp_path)
    def boom(lead): raise RuntimeError("api down")
    r = run_once(conn, boom, limit=3, max_concurrent=3, dry_run=False, now=DAY)
    assert r["errors"] and r["started"] == []
    assert conn.execute("SELECT COUNT(*) FROM leads WHERE status='calling'").fetchone()[0] == 0


def test_webhook_outcomes_update_leads(tmp_path):
    conn = make_db(tmp_path)
    ids = iter(["c1", "c2", "c3"])
    run_once(conn, lambda l: next(ids), limit=3, max_concurrent=3, dry_run=False, now=DAY)
    assert record_call_result(conn, parse_event(event("c1", "interested")))
    assert record_call_result(conn, parse_event(event("c2", "callback")))
    assert record_call_result(conn, parse_event(event("c3", "do_not_call")))
    s = stats(conn)
    assert s["leads_by_status"].get("interested") == 1
    assert s["leads_by_status"].get("callback_requested") == 1
    assert s["suppressed"] == 1 and s["total_call_minutes"] > 0
    # nobody who answered is called again
    assert [l for l in eligible_leads(conn, now=DAY) if l["status"] != "new"] == []


def test_user_opt_out_overrides_agent_outcome():
    r = parse_event(event("c9", "interested", user_text="Please don't call us again"))
    assert r["outcome"] == "do_not_call"


def test_agent_saying_stop_calling_is_not_an_opt_out():
    ev = event("c8", "interested")
    ev["data"]["transcript"][0]["message"] = "I will stop calling if you wish"
    assert parse_event(ev)["outcome"] == "interested"


def test_no_user_speech_is_no_answer_and_retried(tmp_path):
    conn = make_db(tmp_path)
    run_once(conn, lambda l: "c5", limit=1, max_concurrent=1, dry_run=False, now=DAY)
    ev = event("c5")
    ev["data"]["transcript"] = [{"role": "agent", "message": "Hello?"}]
    record_call_result(conn, parse_event(ev))
    row = conn.execute("SELECT status, next_attempt_after FROM leads WHERE attempts=1").fetchone()
    assert row["status"] == "new" and row["next_attempt_after"]


def test_unknown_conversation_is_ignored(tmp_path):
    conn = make_db(tmp_path)
    assert record_call_result(conn, parse_event(event("nope", "interested"))) is False


def test_signature():
    body = json.dumps({"a": 1}).encode()
    ts = str(int(time.time()))
    good = hmac.new(b"secret", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert verify_signature(body, f"t={ts},v0={good}", "secret")
    assert not verify_signature(body, f"t={ts},v0={good}", "wrong")
    assert not verify_signature(body + b"x", f"t={ts},v0={good}", "secret")
    assert not verify_signature(body, None, "secret")
    old = str(int(time.time()) - 99999)
    stale = hmac.new(b"secret", f"{old}.".encode() + body, hashlib.sha256).hexdigest()
    assert not verify_signature(body, f"t={old},v0={stale}", "secret")


def test_daily_cap_limits_calls(tmp_path):
    conn = make_db(tmp_path)
    ids = iter(range(100))
    r = run_once(conn, lambda l: f"d{next(ids)}", limit=10, max_concurrent=10, dry_run=False,
                 now=DAY, daily_cap=1)
    assert len(r["started"]) == 1


def test_followups_lists_only_human_follow_up_outcomes(tmp_path):
    from app.leads_db import followups
    conn = make_db(tmp_path)
    ids = iter(["f1", "f2", "f3"])
    run_once(conn, lambda l: next(ids), limit=3, max_concurrent=3, dry_run=False, now=DAY)
    record_call_result(conn, parse_event(event("f1", "interested")))
    record_call_result(conn, parse_event(event("f2", "callback")))
    record_call_result(conn, parse_event(event("f3", "not_interested")))
    assert {r["outcome"] for r in followups(conn)} == {"interested", "callback"}


def test_dashboard_api_and_page(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import config
    from app.main import app
    monkeypatch.setattr(config, "ADMIN_KEY", "secret")
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "api.db"))
    c = TestClient(app)
    assert c.get("/api/overview").status_code == 401                       # locked without the key
    ok = c.get("/api/overview", headers={"X-Admin-Key": "secret"})
    assert ok.status_code == 200 and {"calls_today", "daily_cap", "lines_in_use", "running"} <= ok.json().keys()
    assert c.get("/api/calls", headers={"X-Admin-Key": "secret"}).json() == []
    assert c.get("/api/followups", headers={"X-Admin-Key": "secret"}).json() == []
    page = c.get("/dashboard")
    assert page.status_code == 200 and "Robofest India caller" in page.text   # page itself holds no secrets


def test_dry_run_does_not_release_stale_calls(tmp_path):
    from datetime import timedelta

    conn = make_db(tmp_path)
    lead = conn.execute("SELECT id FROM leads LIMIT 1").fetchone()
    stale_time = (datetime.now(IST) - timedelta(hours=2)).isoformat()

    conn.execute(
        "UPDATE leads SET status='calling', last_attempt_at=?, next_attempt_after=NULL WHERE id=?",
        (stale_time, lead["id"])
    )
    conn.commit()

    before = conn.execute(
        "SELECT status, last_attempt_at, next_attempt_after FROM leads WHERE id=?",
        (lead["id"],)
    ).fetchone()

    run_once(conn, lambda l: "should-not-call", limit=5,
             max_concurrent=5, dry_run=True, now=DAY)

    after = conn.execute(
        "SELECT status, last_attempt_at, next_attempt_after FROM leads WHERE id=?",
        (lead["id"],)
    ).fetchone()

    assert dict(after) == dict(before)
