"""Lead database for the RoboFest caller (SQLite for the prototype; schema is Postgres-friendly).

Rules enforced here, before any call is ever queued:
  * phone number must normalize to a valid Indian number
  * duplicates are merged on the normalized number
  * a lead needs consent/permission evidence to be eligible
  * suppressed (do-not-call) numbers are never eligible
  * calls only inside the allowed calling window (IST)
"""
import csv
import re
import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))

# Confirm the permitted calling window with Exotel / your telecom provider.
CALL_WINDOW_START = time(9, 0)
CALL_WINDOW_END = time(20, 0)
MAX_ATTEMPTS = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    institution_name TEXT NOT NULL,
    institution_type TEXT,
    city TEXT,
    state TEXT,
    phone TEXT NOT NULL UNIQUE,          -- normalized +91XXXXXXXXXX
    line_type TEXT,                      -- mobile | landline
    contact_person TEXT,
    language_pref TEXT DEFAULT 'en',     -- en | hi | kn
    consent_source TEXT,
    consent_evidence TEXT,
    email TEXT,
    source_id TEXT,                      -- id in the original dataset (e.g. CBSE Aff No)
    status TEXT DEFAULT 'new',           -- new | queued | called | interested | callback | not_interested | do_not_call
    attempts INTEGER DEFAULT 0,
    last_attempt_at TEXT,
    next_attempt_after TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL,
    conversation_id TEXT UNIQUE,
    dialed_at TEXT,
    finished_at TEXT,
    outcome TEXT,
    summary TEXT,
    duration_secs INTEGER,
    language_used TEXT,
    callback_time TEXT,
    contact_name TEXT,
    notify_channel TEXT,                 -- whatsapp | sms | email (how the school wants the details)
    notify_contact TEXT,                 -- number/email they gave, if different from the one we called
    notify_status TEXT,                  -- pending | sent  (NULL = nothing to send)
    notified_at TEXT,
    reservation_id INTEGER
);
CREATE TABLE IF NOT EXISTS campaign_reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'reserved',
    reserved_at TEXT NOT NULL,
    resolved_at TEXT,
    conversation_id TEXT UNIQUE,
    error TEXT
);
CREATE INDEX IF NOT EXISTS idx_reservations_status_time
    ON campaign_reservations(status, reserved_at);
CREATE INDEX IF NOT EXISTS idx_reservations_lead
    ON campaign_reservations(lead_id);

CREATE TABLE IF NOT EXISTS suppression (
    phone TEXT PRIMARY KEY,
    reason TEXT,
    added_at TEXT
);
CREATE TABLE IF NOT EXISTS import_rejects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    row_number INTEGER,
    raw_phone TEXT,
    institution_name TEXT,
    reason TEXT
);
"""


def connect(path: str = "data/leads.db") -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _add_missing_call_columns(conn)
    return conn


def _add_missing_call_columns(conn):
    """Databases created before the notify columns existed get them added in place (no data lost)."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(calls)")}
    if "reservation_id" not in have:
        conn.execute("ALTER TABLE calls ADD COLUMN reservation_id INTEGER")
    for col in ("notify_channel", "notify_contact", "notify_status", "notified_at"):
        if col not in have:
            conn.execute(f"ALTER TABLE calls ADD COLUMN {col} TEXT")
    conn.commit()


def normalize_phone(raw):
    """Return (e164, line_type) or (None, reason).

    Mobile: 10 digits starting 6-9 (optionally +91 / 91 / 0 prefix).
    Landline: written with a leading 0 and STD code (e.g. 080 2345 6789).
    """
    if raw is None:
        return None, "missing phone"
    s = str(raw).strip()
    if not s:
        return None, "missing phone"
    # Excel often turns numbers into floats like 9876543210.0 or 9.87654E+9
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    digits = re.sub(r"\D", "", s)
    if "e+" in s.lower():
        return None, "number damaged by Excel scientific notation"

    had_plus91 = s.startswith("+91") or (digits.startswith("91") and len(digits) == 12)
    if had_plus91:
        digits = digits[2:]
        if len(digits) == 10 and digits[0] in "6789":
            return f"+91{digits}", "mobile"
        return None, "invalid number after country code"

    if digits.startswith("0") and len(digits) in (10, 11, 12):
        national = digits[1:]
        if 9 <= len(national) <= 11:
            return f"+91{national}", "landline"
        return None, "invalid landline"

    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}", "mobile"
    return None, "invalid phone format"


def normalize_language(raw):
    s = (raw or "").strip().lower()
    return {"english": "en", "en": "en", "hindi": "hi", "hi": "hi",
            "kannada": "kn", "kn": "kn"}.get(s, "en")


def add_suppression(conn, phone, reason="opt-out"):
    e164, _ = normalize_phone(phone)
    e164 = e164 or phone
    conn.execute(
        "INSERT OR REPLACE INTO suppression(phone, reason, added_at) VALUES (?,?,?)",
        (e164, reason, datetime.now(IST).isoformat()),
    )
    conn.execute("UPDATE leads SET status='do_not_call' WHERE phone=?", (e164,))
    conn.commit()


def import_csv(conn, csv_path, default_consent_source=None, default_consent_evidence=None):
    """Import a CSV. Returns a summary dict. Rejected rows are stored in import_rejects.

    default_consent_* fill in blank consent columns. Use them only when you really hold
    evidence for the whole file (describe it, e.g. 'Signed opt-in list, Oct 2026').
    """
    summary = {"rows": 0, "imported": 0, "duplicates": 0, "rejected": 0}
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        for i, row in enumerate(csv.DictReader(f), start=2):  # row 1 is the header
            summary["rows"] += 1
            name = (row.get("institution_name") or "").strip()
            e164, info = normalize_phone(row.get("phone"))
            if not name or not e164:
                reason = "missing institution name" if not name else info
                conn.execute(
                    "INSERT INTO import_rejects(row_number, raw_phone, institution_name, reason) VALUES (?,?,?,?)",
                    (i, row.get("phone"), name, reason),
                )
                summary["rejected"] += 1
                continue
            try:
                conn.execute(
                    """INSERT INTO leads(institution_name, institution_type, city, state, phone, line_type,
                       contact_person, language_pref, consent_source, consent_evidence,
                       email, source_id, notes)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (name, (row.get("institution_type") or "").strip(),
                     (row.get("city") or "").strip(), (row.get("state") or "").strip(),
                     e164, info, (row.get("contact_person") or "").strip(),
                     normalize_language(row.get("language_pref")),
                     (row.get("consent_source") or default_consent_source or "").strip(),
                     (row.get("consent_evidence") or default_consent_evidence or "").strip(),
                     (row.get("email") or "").strip(), (row.get("source_id") or "").strip(),
                     (row.get("notes") or "").strip()),
                )
                summary["imported"] += 1
            except sqlite3.IntegrityError:
                # Same number listed for another school: keep ONE lead per number (we call it once)
                # but record every school that uses it so none is lost.
                extra = f"also listed for: {name} (id {(row.get('source_id') or '').strip()}, {(row.get('city') or '').strip()})"
                conn.execute("UPDATE leads SET notes = TRIM(COALESCE(notes,'') || '; ' || ?) WHERE phone=?",
                             (extra, e164))
                summary["duplicates"] += 1
    conn.commit()
    return summary


def within_call_window(now=None):
    now = now or datetime.now(IST)
    return CALL_WINDOW_START <= now.timetz().replace(tzinfo=None) < CALL_WINDOW_END


def eligible_leads(conn, limit=50, now=None):
    """Leads that may be called right now. Never returns suppressed or evidence-less leads."""
    now = now or datetime.now(IST)
    if not within_call_window(now):
        return []
    rows = conn.execute(
        """SELECT * FROM leads
           WHERE status IN ('new', 'callback')
             AND attempts < ?
             AND consent_evidence IS NOT NULL AND TRIM(consent_evidence) <> ''
             AND phone NOT IN (SELECT phone FROM suppression)
             AND (next_attempt_after IS NULL OR next_attempt_after <= ?)
           ORDER BY attempts ASC, id ASC
           LIMIT ?""",
        (MAX_ATTEMPTS, now.isoformat(), limit),
    ).fetchall()
    return rows


# ---------------------------------------------------------------------------
# Call lifecycle (used by the campaign runner and the webhook)
# ---------------------------------------------------------------------------
OUTCOME_TO_STATUS = {
    "interested": "interested",
    "info_pack": "interested",
    "callback": "callback_requested",     # a human follows up; never auto-redialled
    "not_interested": "not_interested",
    "wrong_number": "wrong_number",
    "do_not_call": "do_not_call",
}
RETRY_OUTCOMES = {"no_answer", "failed", "voicemail", "no_result"}


def count_calling(conn):
    return conn.execute("SELECT COUNT(*) FROM leads WHERE status='calling'").fetchone()[0]


def mark_calling(conn, lead_id, conversation_id):
    now = datetime.now(IST).isoformat()
    conn.execute(
        "UPDATE leads SET status='calling', attempts=attempts+1, last_attempt_at=? WHERE id=?",
        (now, lead_id))
    conn.execute("INSERT INTO calls(lead_id, conversation_id, dialed_at) VALUES (?,?,?)",
                 (lead_id, conversation_id, now))
    conn.commit()


def record_call_result(conn, result):
    """Apply a parsed call result (see app/outcomes.py). Returns True if a call was matched."""
    call = conn.execute("SELECT * FROM calls WHERE conversation_id=?",
                        (result["conversation_id"],)).fetchone()
    if call is None:
        return False
    now = datetime.now(IST)
    outcome = result.get("outcome") or "no_result"
    conn.execute(
        """UPDATE calls SET finished_at=?, outcome=?, summary=?, duration_secs=?, language_used=?,
           callback_time=?, contact_name=?, notify_channel=?, notify_contact=?, notify_status=?
           WHERE id=?""",
        (now.isoformat(), outcome, result.get("summary"), result.get("duration_secs"),
         result.get("language_used"), result.get("callback_time"), result.get("contact_name"),
         result.get("notify_channel"), result.get("notify_contact"),
         "pending" if result.get("notify_channel") else None,
         call["id"]))
    lead = conn.execute("SELECT phone FROM leads WHERE id=?", (call["lead_id"],)).fetchone()
    notes = (result.get("summary") or "")[:500]
    if outcome in RETRY_OUTCOMES:
        retry_at = (now + timedelta(hours=24)).isoformat()
        conn.execute("UPDATE leads SET status='new', next_attempt_after=?, notes=COALESCE(notes,'') WHERE id=?",
                     (retry_at, call["lead_id"]))
    else:
        status = OUTCOME_TO_STATUS.get(outcome, "called")
        conn.execute("UPDATE leads SET status=?, next_attempt_after=NULL, "
                     "notes=TRIM(COALESCE(notes,'') || ' | ' || ?) WHERE id=?",
                     (status, notes, call["lead_id"]))
    conn.commit()
    if outcome == "do_not_call":
        add_suppression(conn, lead["phone"], "requested during call")
    return True


def release_stale_calls(conn, minutes=30):
    """Leads stuck in 'calling' (webhook never arrived) go back to the queue."""
    cutoff = (datetime.now(IST) - timedelta(minutes=minutes)).isoformat()
    retry_at = (datetime.now(IST) + timedelta(hours=24)).isoformat()
    cur = conn.execute("UPDATE leads SET status='new', next_attempt_after=? "
                       "WHERE status='calling' AND last_attempt_at < ?", (retry_at, cutoff))
    conn.commit()
    return cur.rowcount


def stats(conn):
    by_status = {r["status"]: r["n"] for r in
                 conn.execute("SELECT status, COUNT(*) AS n FROM leads GROUP BY status")}
    by_outcome = {r["outcome"]: r["n"] for r in conn.execute(
        "SELECT outcome, COUNT(*) AS n FROM calls WHERE outcome IS NOT NULL GROUP BY outcome")}
    total_calls, avg_dur, total_secs = conn.execute(
        "SELECT COUNT(*), AVG(duration_secs), SUM(duration_secs) FROM calls").fetchone()
    return {
        "leads_total": sum(by_status.values()),
        "leads_by_status": by_status,
        "suppressed": conn.execute("SELECT COUNT(*) FROM suppression").fetchone()[0],
        "calls_total": total_calls,
        "calls_by_outcome": by_outcome,
        "avg_call_secs": round(avg_dur or 0, 1),
        "total_call_minutes": round((total_secs or 0) / 60, 1),
    }


# ---------------------------------------------------------------------------
# Daily cap and follow-ups
# ---------------------------------------------------------------------------
def calls_started_today(conn, now=None):
    now = now or datetime.now(IST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    return conn.execute("SELECT COUNT(*) FROM calls WHERE dialed_at >= ?", (start,)).fetchone()[0]


def followups(conn):
    """Leads a human at Novatech should contact: interested, info requested, or callback wanted."""
    return conn.execute(
        """SELECT l.institution_name, l.city, l.phone, l.email, l.contact_person, c.outcome,
                  c.contact_name, c.callback_time, c.language_used, c.summary, c.finished_at,
                  c.id AS call_id, c.notify_channel, c.notify_contact, c.notify_status
           FROM calls c JOIN leads l ON l.id = c.lead_id
           WHERE c.outcome IN ('interested', 'info_pack', 'callback') OR c.notify_channel IS NOT NULL
           ORDER BY c.id DESC""").fetchall()


def pending_notifications(conn):
    """Schools that asked for details (WhatsApp / text / email) and have not been sent them yet."""
    return conn.execute(
        """SELECT c.id AS call_id, l.institution_name, l.city, l.phone, c.contact_name,
                  c.notify_channel, c.notify_contact, c.language_used, c.finished_at
           FROM calls c JOIN leads l ON l.id = c.lead_id
           WHERE c.notify_status = 'pending'
           ORDER BY c.id""").fetchall()


def mark_notified(conn, call_id, status="sent"):
    """Record that the details were sent (or put back to 'pending'). False if there was nothing to mark."""
    if status not in ("sent", "pending"):
        raise ValueError("status must be 'sent' or 'pending'")
    stamp = datetime.now(IST).isoformat() if status == "sent" else None
    cur = conn.execute(
        "UPDATE calls SET notify_status=?, notified_at=? WHERE id=? AND notify_channel IS NOT NULL",
        (status, stamp, call_id))
    conn.commit()
    return cur.rowcount == 1
