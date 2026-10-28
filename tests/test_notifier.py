from datetime import datetime

from app import notifier
from app.campaign import run_once
from app.leads_db import IST, add_suppression, connect, import_csv, pending_notifications, record_call_result
from app.outcomes import parse_event

DAY = datetime(2026, 10, 24, 11, 0, tzinfo=IST)


def make_db(tmp_path):
    conn = connect(str(tmp_path / "n.db"))
    import_csv(conn, "data/sample_leads.csv")
    return conn


def finish(conn, conv, outcome, channel=None, contact=None):
    results = {"outcome": {"value": outcome}}
    if channel:
        results["notify_channel"] = {"value": channel}
    if contact:
        results["notify_contact"] = {"value": contact}
    ev = {"type": "post_call_transcription", "data": {
        "conversation_id": conv,
        "transcript": [{"role": "agent", "message": "Hi"}, {"role": "user", "message": "yes please"}],
        "analysis": {"transcript_summary": "ok", "data_collection_results": results},
        "metadata": {"call_duration_secs": 60}}}
    record_call_result(conn, parse_event(ev))


def start(conn, n):
    ids = iter(f"c{i}" for i in range(n))
    run_once(conn, lambda lead: next(ids), limit=n, max_concurrent=n, dry_run=False, now=DAY)


class Outbox:
    def __init__(self, fail=False):
        self.mails, self.fail = [], fail

    def __call__(self, to, subject, body):
        if self.fail:
            raise RuntimeError("smtp down")
        self.mails.append((to, subject, body))


def test_message_only_contains_confirmed_facts():
    body = notifier.build_message("Sample Public School", "Mrs. Rao")
    assert body.startswith("Hello Mrs. Rao,") and "robofestindia.net" in body
    assert "9019247247" in body and "info@robofestindia.com" in body
    assert "still being confirmed" in body
    for banned in ("₹", "Rs", "deadline:", "scholarship", "discount"):
        assert banned not in body


def test_dry_run_sends_nothing_and_changes_nothing(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 1)
    finish(conn, "c0", "info_pack", "email", "head@school.example")
    box = Outbox()
    r = notifier.send_pending(conn, email_sender=box, dry_run=True)
    assert r["sent"][0]["to"] == "head@school.example" and r["sent"][0]["would_send"]
    assert box.mails == [] and len(pending_notifications(conn)) == 1


def test_email_is_sent_and_marked_sent(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 1)
    finish(conn, "c0", "info_pack", "email", "head@school.example")
    box = Outbox()
    r = notifier.send_pending(conn, email_sender=box, dry_run=False)
    assert [m[0] for m in box.mails] == ["head@school.example"]
    assert box.mails[0][1] == notifier.SUBJECT and len(r["sent"]) == 1
    assert pending_notifications(conn) == []
    assert notifier.send_pending(conn, email_sender=box, dry_run=False)["sent"] == []   # never twice


def test_whatsapp_and_sms_are_left_for_a_person(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 2)
    finish(conn, "c0", "info_pack", "whatsapp")
    finish(conn, "c1", "info_pack", "sms")
    box = Outbox()
    r = notifier.send_pending(conn, email_sender=box, dry_run=False)
    assert box.mails == [] and len(r["skipped"]) == 2
    assert len(pending_notifications(conn)) == 2


def test_bad_email_is_skipped_and_stays_pending(tmp_path):
    conn = make_db(tmp_path)               # sample leads have no email on record to fall back to
    start(conn, 1)
    finish(conn, "c0", "info_pack", "email", "not an email")
    box = Outbox()
    r = notifier.send_pending(conn, email_sender=box, dry_run=False)
    assert r["sent"] == [] and box.mails == []
    assert r["skipped"][0]["reason"] == "no valid email address"
    assert len(pending_notifications(conn)) == 1


def test_falls_back_to_email_on_record(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 1)
    conn.execute("UPDATE leads SET email='office@school.example'")
    conn.commit()
    finish(conn, "c0", "info_pack", "email")          # asked for email but no address was captured
    box = Outbox()
    notifier.send_pending(conn, email_sender=box, dry_run=False)
    assert [m[0] for m in box.mails] == ["office@school.example"]


def test_send_failure_keeps_item_pending_for_retry(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 1)
    finish(conn, "c0", "info_pack", "email", "head@school.example")
    r = notifier.send_pending(conn, email_sender=Outbox(fail=True), dry_run=False)
    assert r["errors"] and r["sent"] == [] and len(pending_notifications(conn)) == 1


def test_suppressed_numbers_are_never_sent_to(tmp_path):
    conn = make_db(tmp_path)
    start(conn, 1)
    finish(conn, "c0", "info_pack", "email", "head@school.example")
    phone = conn.execute("SELECT l.phone FROM calls c JOIN leads l ON l.id=c.lead_id").fetchone()[0]
    add_suppression(conn, phone, "asked to stop")
    box = Outbox()
    assert notifier.send_pending(conn, email_sender=box, dry_run=False)["sent"] == []
    assert box.mails == []


def test_endpoint_is_locked_and_defaults_to_dry_run(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import config
    from app.main import app
    monkeypatch.setattr(config, "ADMIN_KEY", "secret")
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "e.db"))
    monkeypatch.setattr(config, "NOTIFY_DRY_RUN", True)
    c = TestClient(app)
    assert c.post("/notifications/send-pending").status_code == 401
    ok = c.post("/notifications/send-pending", headers={"X-Admin-Key": "secret"})
    assert ok.status_code == 200 and ok.json()["dry_run"] is True
