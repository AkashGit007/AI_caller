from datetime import datetime

from app.campaign import run_once
from app.leads_db import (IST, connect, followups, import_csv, mark_notified, pending_notifications,
                          record_call_result)
from app.outcomes import normalize_channel, parse_event

DAY = datetime(2026, 10, 24, 11, 0, tzinfo=IST)


def make_db(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    import_csv(conn, "data/sample_leads.csv")
    return conn


def event(conv_id, outcome, channel=None, contact=None, user_text="Yes please send it"):
    results = {"outcome": {"value": outcome}}
    if channel is not None:
        results["notify_channel"] = {"value": channel}
    if contact is not None:
        results["notify_contact"] = {"value": contact}
    return {"type": "post_call_transcription", "data": {
        "conversation_id": conv_id,
        "transcript": [{"role": "agent", "message": "Hello"}, {"role": "user", "message": user_text}],
        "analysis": {"transcript_summary": "ok", "data_collection_results": results},
        "metadata": {"call_duration_secs": 80}}}


def start_calls(conn, n):
    ids = iter(f"c{i}" for i in range(n))
    run_once(conn, lambda lead: next(ids), limit=n, max_concurrent=n, dry_run=False, now=DAY)


def test_channel_words_are_understood():
    assert normalize_channel("WhatsApp") == "whatsapp"
    assert normalize_channel("text message") == "sms"
    assert normalize_channel("SMS") == "sms"
    assert normalize_channel("E-mail") == "email"
    assert normalize_channel("none") is None and normalize_channel(None) is None


def test_choice_is_saved_and_listed_as_pending(tmp_path):
    conn = make_db(tmp_path)
    start_calls(conn, 2)
    record_call_result(conn, parse_event(event("c0", "info_pack", "whatsapp", "+919800000001")))
    record_call_result(conn, parse_event(event("c1", "info_pack", "text message")))
    rows = {r["notify_channel"]: r for r in pending_notifications(conn)}
    assert set(rows) == {"whatsapp", "sms"}
    assert rows["whatsapp"]["notify_contact"] == "+919800000001"
    assert rows["sms"]["notify_contact"] is None            # same number we called
    assert {r["notify_status"] for r in followups(conn)} == {"pending"}


def test_mark_sent_removes_from_pending_and_stamps_time(tmp_path):
    conn = make_db(tmp_path)
    start_calls(conn, 1)
    record_call_result(conn, parse_event(event("c0", "info_pack", "whatsapp")))
    call_id = pending_notifications(conn)[0]["call_id"]
    assert mark_notified(conn, call_id) is True
    assert pending_notifications(conn) == []
    row = conn.execute("SELECT notify_status, notified_at FROM calls WHERE id=?", (call_id,)).fetchone()
    assert row["notify_status"] == "sent" and row["notified_at"]
    assert mark_notified(conn, 9999) is False               # unknown call


def test_nothing_is_queued_for_opt_out_or_not_interested(tmp_path):
    conn = make_db(tmp_path)
    start_calls(conn, 3)
    record_call_result(conn, parse_event(event("c0", "not_interested", "whatsapp")))
    record_call_result(conn, parse_event(event("c1", "info_pack", "whatsapp", user_text="stop calling me")))
    record_call_result(conn, parse_event(event("c2", "do_not_call", "sms")))
    assert pending_notifications(conn) == []


def test_no_choice_means_nothing_to_send(tmp_path):
    conn = make_db(tmp_path)
    start_calls(conn, 1)
    record_call_result(conn, parse_event(event("c0", "interested", "none")))
    assert pending_notifications(conn) == []


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, lead_id INTEGER, conversation_id TEXT)")
    raw.execute("INSERT INTO calls (lead_id, conversation_id) VALUES (1, 'keepme')")
    raw.commit(); raw.close()
    conn = connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(calls)")}
    assert {"notify_channel", "notify_contact", "notify_status", "notified_at"} <= cols
    assert conn.execute("SELECT conversation_id FROM calls").fetchone()[0] == "keepme"
