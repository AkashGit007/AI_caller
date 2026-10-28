"""Turn an ElevenLabs post-call webhook event into a simple result dict.

In the ElevenLabs dashboard (agent > Analysis > Data collection) add these items so the
agent reports a structured result after every call:
    outcome        string: one of interested | info_pack | callback | not_interested |
                   wrong_number | do_not_call | no_answer | voicemail
    callback_time  string: when they asked to be called back, if any
    contact_name   string: name of the coordinator they spoke to, if given
    language_used  string: language the person spoke (en, hi, kn...); agent itself speaks English only
    notify_channel string: whatsapp | sms | email | none   (how the person wants to receive details)
    notify_contact string: the number or email they asked us to use, only if it is NOT the number
                   we called; otherwise leave empty
"""

OPT_OUT_PHRASES = (
    "don't call", "dont call", "do not call", "stop calling", "remove my number",
    "remove our number", "not call again", "never call", "don't ring",
)

SYNONYMS = {
    "interested": "interested", "qualified": "interested",
    "info_pack": "info_pack", "send_info": "info_pack", "information_pack": "info_pack",
    "callback": "callback", "call_back": "callback", "callback_requested": "callback",
    "not_interested": "not_interested", "declined": "not_interested",
    "wrong_number": "wrong_number",
    "do_not_call": "do_not_call", "dnc": "do_not_call", "opt_out": "do_not_call",
    "no_answer": "no_answer", "voicemail": "voicemail", "failed": "failed",
}


# Outcomes after which we must never send anything to the school.
NO_DETAILS_OUTCOMES = {"do_not_call", "not_interested", "wrong_number", "failed",
                       "no_answer", "voicemail", "no_result"}

CHANNELS = {
    "whatsapp": "whatsapp", "whats app": "whatsapp", "wa": "whatsapp",
    "sms": "sms", "text": "sms", "text message": "sms", "text_message": "sms",
    "email": "email", "e-mail": "email", "mail": "email",
}


def normalize_channel(raw):
    """whatsapp | sms | email, or None (no choice, 'none', or anything we do not recognise)."""
    if raw is None:
        return None
    return CHANNELS.get(str(raw).strip().lower())


def _value(results, key):
    item = (results or {}).get(key) or {}
    v = item.get("value") if isinstance(item, dict) else item
    return v if v not in ("", None) else None


def user_opted_out(transcript):
    """True if the PERSON on the call (not the agent) asked not to be called again."""
    for turn in transcript or []:
        if (turn.get("role") or "").lower() != "user":
            continue
        text = (turn.get("message") or "").lower().replace("\u2019", "'")
        if any(p in text for p in OPT_OUT_PHRASES):
            return True
    return False


def parse_event(event):
    """Return a result dict for 'post_call_transcription' / 'call_initiation_failure', else None."""
    etype = event.get("type")
    data = event.get("data") or {}
    conv_id = data.get("conversation_id")
    if not conv_id:
        return None
    if etype == "call_initiation_failure":
        return {"conversation_id": conv_id, "outcome": "failed",
                "summary": "call could not be started"}
    if etype != "post_call_transcription":
        return None

    analysis = data.get("analysis") or {}
    results = analysis.get("data_collection_results") or {}
    raw = _value(results, "outcome")
    outcome = SYNONYMS.get(str(raw).strip().lower().replace(" ", "_")) if raw else None
    transcript = data.get("transcript") or []

    # Safety first: an explicit opt-out by the person always wins over what the agent reported.
    if user_opted_out(transcript):
        outcome = "do_not_call"
    if outcome is None:
        user_turns = [t for t in transcript if (t.get("role") or "").lower() == "user"]
        outcome = "no_answer" if not user_turns else "no_result"

    channel = normalize_channel(_value(results, "notify_channel"))
    contact = _value(results, "notify_contact")
    contact = str(contact).strip()[:120] if contact else None
    if outcome in NO_DETAILS_OUTCOMES:       # opted out / not interested: never queue a message
        channel, contact = None, None

    meta = data.get("metadata") or {}
    return {
        "conversation_id": conv_id,
        "outcome": outcome,
        "summary": analysis.get("transcript_summary"),
        "duration_secs": meta.get("call_duration_secs"),
        "language_used": _value(results, "language_used"),
        "callback_time": _value(results, "callback_time"),
        "contact_name": _value(results, "contact_name"),
        "notify_channel": channel,
        "notify_contact": contact,
    }
