"""Single source of truth for the ElevenLabs agent settings.

create_agent.py (new agent) and update_agent.py (existing agent) both build their payload here,
so the two can never drift apart.

Dynamic variables: app/dialer.py sends `school_name` and `greeting` with every call. They are used
in FIRST_MESSAGE and in system_prompt.md as {{school_name}} / {{greeting}}. The placeholders below
are what the ElevenLabs "Test AI agent" button uses, because no dialer is involved there.
"""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PROMPT_FILE = BASE / "system_prompt.md"
KNOWLEDGE_FILE = BASE / "knowledge" / "robofest_facts.md"

DEFAULT_VOICE_ID = "aMSt68OGf4xUZAnLpTU8"   # ElevenLabs quickstart sample; pick a real Indian voice

# Values the agent may report as `outcome` (must match SYNONYMS in app/outcomes.py).
OUTCOMES = ["interested", "info_pack", "callback", "not_interested",
            "wrong_number", "do_not_call", "no_answer", "voicemail"]

DYNAMIC_VARIABLE_PLACEHOLDERS = {
    "school_name": "your school",
    "greeting": "Hello",
}

FIRST_MESSAGE = (
    "{{greeting}} This is Riya, an AI assistant calling from Novatech Robo "
    "about Robofest India, a student robotics competition. "
    "Could I speak with whoever looks after STEM or robotics activities at {{school_name}}?"
)

VOICEMAIL_MESSAGE = ("Hello, this is Riya from Novatech Robo about a student robotics programme. "
                     "We will try again later. Thank you.")

DATA_COLLECTION = {
    "outcome": {
        "type": "string", "enum": OUTCOMES,
        "description": ("How the call ended. interested = wants to take part or hear more; "
                        "info_pack = asked for details to be sent; callback = wants the Novatech team "
                        "to call back; not_interested; wrong_number; do_not_call = asked not to be "
                        "called again; no_answer = nobody spoke; voicemail = reached voicemail."),
    },
    "callback_time": {
        "type": "string",
        "description": "When the person asked to be called back, in their own words. Empty if none.",
    },
    "contact_name": {
        "type": "string",
        "description": "Name of the coordinator or person we spoke to, if they gave it. Empty if none.",
    },
    "language_used": {
        "type": "string",
        "description": ("The main language the person spoke, as a short code or name (en, hi, kn, ta...). "
                        "The agent only speaks English, so this tells the Novatech team which language "
                        "to use when they call back."),
    },
    "notify_channel": {
        "type": "string", "enum": ["whatsapp", "sms", "email", "none"],
        "description": "How the person asked to receive the details. none if they did not ask for any.",
    },
    "notify_contact": {
        "type": "string",
        "description": ("The phone number or email address they asked us to use, ONLY if it is not "
                        "the number we called. Empty otherwise."),
    },
}


def built_in_tools():
    """Without end_call the agent cannot hang up when someone says 'don't call again'."""
    return {
        "end_call": {
            "type": "system", "name": "end_call",
            "description": ("End the call after a polite goodbye, or immediately when the person "
                            "says they are not interested or asks not to be called again."),
            "params": {"system_tool_type": "end_call"},
        },
        "voicemail_detection": {
            "type": "system", "name": "voicemail_detection",
            "params": {"system_tool_type": "voicemail_detection",
                       "voicemail_message": VOICEMAIL_MESSAGE},
        },
    }


def read_prompt():
    return PROMPT_FILE.read_text(encoding="utf-8")


def conversation_config(voice_id=None, tts_model=None):
    voice_id = voice_id or os.getenv("VOICE_ID") or DEFAULT_VOICE_ID
    # The agent is English-only, so any English TTS model works. eleven_flash_v2_5 is a good default;
    # compare it with a more expressive model in the dashboard.
    tts_model = tts_model or os.getenv("TTS_MODEL") or "eleven_flash_v2_5"
    return {
        "tts": {"voice_id": voice_id, "model_id": tts_model},
        "agent": {
            "language": "en",
            "first_message": FIRST_MESSAGE,
            "dynamic_variables": {"dynamic_variable_placeholders": DYNAMIC_VARIABLE_PLACEHOLDERS},
            "prompt": {"prompt": read_prompt(), "built_in_tools": built_in_tools()},
        },
    }


def platform_settings():
    return {"data_collection": DATA_COLLECTION}
