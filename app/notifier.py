"""Send the Robofest details to schools that asked for them on a call.

Channels:
  email      sent here over SMTP (set SMTP_* in .env).
  sms        NOT automated: needs a gateway account and DLT-registered templates in India.
  whatsapp   NOT automated: WhatsApp Business only allows a first message through an approved template.
Items for sms/whatsapp stay 'pending' on the dashboard so a person can send them and press "sent".

Safety rules:
  * NOTIFY_DRY_RUN is true by default: nothing is sent, you only see what WOULD be sent.
  * Only rows the call webhook queued as 'pending' are considered (never opt-outs / not interested).
  * Suppressed numbers are skipped.
  * The message contains only facts from knowledge/robofest_facts.md: no date, venue, fee or deadline.
"""
import re
import smtplib
from email.message import EmailMessage

from app import config
from app.leads_db import mark_notified, normalize_phone

WEBSITE = "robofestindia.net"
NOVATECH_PHONE = "9019247247"
NOVATECH_EMAIL = "info@robofestindia.com"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SUBJECT = "Robofest India: details from Novatech Robo"


def build_message(school, contact_name=None):
    greet = f"Hello {contact_name}," if contact_name else "Hello,"
    return (
        f"{greet}\n\n"
        f"Thank you for speaking with Riya, the AI assistant of Novatech Robo, about Robofest India "
        f"for {school}.\n\n"
        "Robofest is an international autonomous-robotics programme from Lawrence Technological "
        "University in the USA. Students design, build and program their own robots, with a teacher "
        "or mentor as coach. Junior is usually grades 5 to 8 and Senior is grades 9 to 12.\n\n"
        f"Schools register themselves on the Robofest India website: {WEBSITE}\n\n"
        "The India event date, venue, fees and registration deadline are still being confirmed. "
        "The Novatech team will share them as soon as they are final.\n\n"
        f"Questions? Call Novatech Robo on {NOVATECH_PHONE} or write to {NOVATECH_EMAIL}.\n\n"
        "Regards,\nNovatech Robo"
    )


def resolve_recipient(row):
    """(address, problem). Prefer what the person gave on the call, else the number/email on record."""
    channel = row["notify_channel"]
    given = (row["notify_contact"] or "").strip()
    if channel == "email":
        for cand in (given, (row["email"] or "").strip()):
            if cand and EMAIL_RE.match(cand):
                return cand, None
        return None, "no valid email address"
    if given:
        e164, info = normalize_phone(given)
        return (e164, None) if e164 else (None, f"given number unusable: {info}")
    return row["phone"], None


def send_email(to, subject, body):
    if not (config.SMTP_HOST and config.SMTP_FROM):
        raise RuntimeError("SMTP_HOST and SMTP_FROM are not set in .env")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, to, subject
    msg.set_content(body)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
        smtp.starttls()
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)


def pending_rows(conn, limit=50):
    return conn.execute(
        """SELECT c.id AS call_id, l.institution_name, l.phone, l.email, c.contact_name,
                  c.notify_channel, c.notify_contact
           FROM calls c JOIN leads l ON l.id = c.lead_id
           WHERE c.notify_status = 'pending'
             AND l.phone NOT IN (SELECT phone FROM suppression)
           ORDER BY c.id LIMIT ?""", (limit,)).fetchall()


def send_pending(conn, email_sender=send_email, dry_run=True, limit=50):
    result = {"dry_run": dry_run, "sent": [], "skipped": [], "errors": []}
    for row in pending_rows(conn, limit):
        info = {"call_id": row["call_id"], "school": row["institution_name"],
                "channel": row["notify_channel"]}
        if row["notify_channel"] != "email":
            result["skipped"].append({**info, "reason": "not automated: send by hand, then press 'sent'"})
            continue
        to, problem = resolve_recipient(row)
        if problem:
            result["skipped"].append({**info, "reason": problem})
            continue
        if dry_run:
            result["sent"].append({**info, "to": to, "would_send": True})
            continue
        try:
            email_sender(to, SUBJECT, build_message(row["institution_name"], row["contact_name"]))
            mark_notified(conn, row["call_id"], "sent")
            result["sent"].append({**info, "to": to})
        except Exception as exc:       # stays pending, so the next run retries it
            result["errors"].append({**info, "to": to, "error": str(exc)})
    return result
