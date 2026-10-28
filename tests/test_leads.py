from datetime import datetime

from app.campaign import run_once
from app.leads_db import (IST, add_suppression, connect, eligible_leads, import_csv,
                          normalize_phone, record_call_result)

DAYTIME = datetime(2026, 10, 24, 11, 0, tzinfo=IST)
NIGHT = datetime(2026, 10, 24, 22, 30, tzinfo=IST)


def make_db(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    summary = import_csv(conn, "data/sample_leads.csv")
    return conn, summary


def test_phone_normalization():
    assert normalize_phone("9876543210") == ("+919876543210", "mobile")
    assert normalize_phone("+91 98765 43210") == ("+919876543210", "mobile")
    assert normalize_phone("919876543210") == ("+919876543210", "mobile")
    assert normalize_phone("9876543210.0") == ("+919876543210", "mobile")
    assert normalize_phone("080 2345 6789")[1] == "landline"
    assert normalize_phone("12345")[0] is None
    assert normalize_phone("")[0] is None
    assert normalize_phone("9.87654E+9")[0] is None


def test_import_summary(tmp_path):
    _, s = make_db(tmp_path)
    assert s == {"rows": 6, "imported": 4, "duplicates": 1, "rejected": 1}


def test_requires_evidence_and_window(tmp_path):
    conn, _ = make_db(tmp_path)
    names = [r["institution_name"] for r in eligible_leads(conn, now=DAYTIME)]
    assert "No Evidence School" not in names
    assert len(names) == 3
    assert eligible_leads(conn, now=NIGHT) == []


def test_suppression_blocks_calls(tmp_path):
    conn, _ = make_db(tmp_path)
    add_suppression(conn, "9876543210")
    phones = [r["phone"] for r in eligible_leads(conn, now=DAYTIME)]
    assert "+919876543210" not in phones


def finish_first_call(conn, outcome):
    """Dial the first eligible lead (fake dialer) and report its result like the webhook would."""
    lead = eligible_leads(conn, now=DAYTIME)[0]
    run_once(conn, lambda l: "conv-1", limit=1, max_concurrent=1, dry_run=False, now=DAYTIME)
    record_call_result(conn, {"conversation_id": "conv-1", "outcome": outcome})
    return lead


def test_do_not_call_outcome_suppresses(tmp_path):
    conn, _ = make_db(tmp_path)
    lead = finish_first_call(conn, "do_not_call")
    assert lead["phone"] not in [r["phone"] for r in eligible_leads(conn, now=DAYTIME)]
    assert conn.execute("SELECT COUNT(*) FROM suppression WHERE phone=?", (lead["phone"],)).fetchone()[0] == 1


def test_no_answer_waits_before_retry(tmp_path):
    conn, _ = make_db(tmp_path)
    lead = finish_first_call(conn, "no_answer")
    assert lead["phone"] not in [r["phone"] for r in eligible_leads(conn, now=DAYTIME)]
