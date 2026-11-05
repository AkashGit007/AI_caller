"""Pick callable leads and start calls. The dialer is passed in, so this is easy to test."""
from app.leads_db import (calls_started_today, count_calling, eligible_leads, mark_calling,
                          release_stale_calls)


def run_once(conn, dialer, limit=5, max_concurrent=2, dry_run=True, now=None, daily_cap=None):
    if not dry_run:
        release_stale_calls(conn)
    slots = max(0, max_concurrent - count_calling(conn))
    take = min(limit, slots)
    if daily_cap is not None:
        take = min(take, max(0, daily_cap - calls_started_today(conn, now)))
    leads = eligible_leads(conn, limit=take, now=now) if take > 0 else []
    result = {"dry_run": dry_run, "slots_free": slots, "selected": len(leads),
              "started": [], "errors": []}
    for lead in leads:
        info = {"lead_id": lead["id"], "school": lead["institution_name"], "phone": lead["phone"]}
        if dry_run:                       # dry run: show who WOULD be called, touch nothing
            result["started"].append(info)
            continue
        try:
            conv_id = dialer(lead)
            mark_calling(conn, lead["id"], conv_id)
            result["started"].append({**info, "conversation_id": conv_id})
        except Exception as exc:          # lead stays queued; nothing is marked as called
            result["errors"].append({**info, "error": str(exc)})
    return result
