"""Start one outbound call through ElevenLabs (Exotel outbound endpoint).

Prerequisite: your Exotel number is connected in ElevenLabs (run connect_exotel.py or use
Agents > Phone numbers), which gives you an AGENT_PHONE_NUMBER_ID.

Every call carries two dynamic variables that the agent's first message and prompt use:
    school_name   the school being called, so a receptionist knows what this is about
    greeting      "Hello, good morning!" / "good afternoon" / "good evening" for the IST time of day
"""
import re
from datetime import datetime

from app import config
from app.leads_db import IST


def greeting_for(now=None):
    hour = (now or datetime.now(IST)).hour
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return f"Hello, good {part}!"


def clean_school_name(raw):
    """Tidy a dataset name for speech: no stray commas or spaces, bounded length."""
    name = re.sub(r"\s+", " ", str(raw or "")).strip(" ,;.-")
    return name[:80] or "your school"


def build_payload(lead, now=None):
    return {
        "agent_id": config.AGENT_ID,
        "agent_phone_number_id": config.AGENT_PHONE_NUMBER_ID,
        "to_number": lead["phone"],                      # E.164, e.g. +918025300408
        "conversation_initiation_client_data": {
            "dynamic_variables": {
                "school_name": clean_school_name(lead["institution_name"]),
                "greeting": greeting_for(now),
            },
        },
    }


def place_call(lead):
    if config.DRY_RUN:
        raise RuntimeError('Live calling is disabled: DRY_RUN=true')

    import httpx  # installed together with the elevenlabs package

    resp = httpx.post(
        f"{config.ELEVENLABS_BASE_URL}/v1/convai/exotel/outbound-call",
        headers={"xi-api-key": config.ELEVENLABS_API_KEY},
        json=build_payload(lead),
        timeout=30,
    )
    resp.raise_for_status()
    body = resp.json()
    if not body.get("success", True) or not body.get("conversation_id"):
        raise RuntimeError(f"ElevenLabs did not start the call: {body}")
    return body["conversation_id"]
