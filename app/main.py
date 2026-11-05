"""FastAPI server: runs the calling campaign and receives results from ElevenLabs.

Start:   uvicorn app.main:app --reload
Docs:    http://127.0.0.1:8000/docs
Dashboard: http://127.0.0.1:8000/dashboard?key=YOUR_ADMIN_KEY
"""
import csv
import io
import json
from contextlib import contextmanager

from fastapi import FastAPI, Header, HTTPException, Request
from pathlib import Path

from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel

from app import config
from app.campaign import run_once
from app.dialer import place_call
from app.leads_db import (add_suppression, calls_started_today, connect, count_calling, followups,
                          mark_notified, pending_notifications, record_call_result, stats,
                          within_call_window)
from app.notifier import send_pending
from app.outcomes import parse_event
from app.scheduler import dialer_loop
from app.webhook_security import verify_signature

app = FastAPI(title="Novatech RoboFest caller")


@contextmanager
def db():
    """One short-lived connection per request, always closed (use: `with db() as conn:`)."""
    conn = connect(config.DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def require_admin(key):
    if not config.ADMIN_KEY or key != config.ADMIN_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing admin key")


@app.get("/health")
def health():
    return {"ok": True, "dry_run": config.DRY_RUN, "max_concurrent": config.MAX_CONCURRENT}


@app.post("/campaign/run-once")
def campaign_run_once(limit: int = 5, x_admin_key: str = Header(default="")):
    """Start up to `limit` calls (never more than MAX_CONCURRENT at once).
    With DRY_RUN=true (the default) it only lists who would be called."""
    require_admin(x_admin_key)
    with db() as conn:
        return run_once(conn, place_call, limit=limit, max_concurrent=config.MAX_CONCURRENT,
                        dry_run=config.DRY_RUN, daily_cap=config.DAILY_CALL_CAP)


@app.post("/campaign/start")
async def campaign_start(x_admin_key: str = Header(default="")):
    """Start the automatic dialer loop (still does nothing while DRY_RUN=true)."""
    require_admin(x_admin_key)
    dialer_loop.start()
    return {"running": dialer_loop.running, "dry_run": config.DRY_RUN}


@app.post("/campaign/stop")
def campaign_stop(x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    dialer_loop.stop()
    return {"running": dialer_loop.running}


@app.get("/campaign/status")
def campaign_status(x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    return {"running": dialer_loop.running, "dry_run": config.DRY_RUN, "last_tick": dialer_loop.last}


@app.get("/export/followups.csv", response_class=PlainTextResponse)
def export_followups(x_admin_key: str = Header(default="")):
    """CSV of schools the Novatech team should contact (interested / info pack / callback)."""
    require_admin(x_admin_key)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["school", "city", "phone", "email", "contact_on_record", "outcome", "contact_name",
                "callback_time", "language", "summary", "call_finished",
                "call_id", "send_via", "send_to", "details_status"])
    with db() as conn:
        for r in followups(conn):
            w.writerow(list(r))
    return buf.getvalue()


class SuppressIn(BaseModel):
    phone: str
    reason: str = "manual opt-out"


@app.post("/suppress")
def suppress(body: SuppressIn, x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    with db() as conn:
        add_suppression(conn, body.phone, body.reason)
    return {"suppressed": body.phone}


@app.get("/stats")
def get_stats(x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    with db() as conn:
        return stats(conn)


@app.post("/webhooks/elevenlabs")
async def elevenlabs_webhook(request: Request):
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("elevenlabs-signature"), config.WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Bad signature")
    result = parse_event(json.loads(raw))
    with db() as conn:
        matched = record_call_result(conn, result) if result else False
    return {"received": True, "matched": matched}      # always 200 so ElevenLabs does not retry


@app.get("/api/overview")
def api_overview(x_admin_key: str = Header(default="")):
    """Everything the dashboard's top section needs, in one request."""
    require_admin(x_admin_key)
    with db() as conn:
        return {
            **stats(conn),
            "running": dialer_loop.running,
            "dry_run": config.DRY_RUN,
            "max_concurrent": config.MAX_CONCURRENT,
            "daily_cap": config.DAILY_CALL_CAP,
            "calls_today": calls_started_today(conn),
            "lines_in_use": count_calling(conn),
            "in_window": within_call_window(),
            "last_tick": dialer_loop.last,
        }


@app.get("/api/calls")
def api_calls(limit: int = 200, x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    with db() as conn:
        rows = conn.execute(
            """SELECT l.institution_name AS school, l.city, l.phone, c.outcome, c.duration_secs,
                      c.contact_name, c.callback_time, c.language_used, c.summary, c.dialed_at
               FROM calls c JOIN leads l ON l.id = c.lead_id
               ORDER BY c.id DESC LIMIT ?""", (min(max(limit, 1), 1000),)).fetchall()
        return [dict(r) for r in rows]


@app.get("/api/notifications")
def api_notifications(x_admin_key: str = Header(default="")):
    """Schools waiting to be sent details, and the channel each one chose."""
    require_admin(x_admin_key)
    with db() as conn:
        return [dict(r) for r in pending_notifications(conn)]


@app.post("/notifications/send-pending")
def notifications_send_pending(x_admin_key: str = Header(default="")):
    """Email the details to schools that asked for them. Honours NOTIFY_DRY_RUN (default true).
    WhatsApp/text requests are not automated; they stay pending for a person to send."""
    require_admin(x_admin_key)
    with db() as conn:
        return send_pending(conn, dry_run=config.NOTIFY_DRY_RUN)


@app.post("/notifications/{call_id}/sent")
def notification_sent(call_id: int, x_admin_key: str = Header(default="")):
    """Mark one school's details as sent, so nobody sends them twice."""
    require_admin(x_admin_key)
    with db() as conn:
        done = mark_notified(conn, call_id, "sent")
    if not done:
        raise HTTPException(status_code=404, detail="No such call, or that school chose no channel")
    return {"call_id": call_id, "notify_status": "sent"}


@app.get("/api/followups")
def api_followups(x_admin_key: str = Header(default="")):
    require_admin(x_admin_key)
    with db() as conn:
        return [dict(r) for r in followups(conn)]


@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard():
    """The page itself holds no data or secrets; it asks for the admin key, then calls /api/*."""
    return (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")
