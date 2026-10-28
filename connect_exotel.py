"""Connect your Exotel number to ElevenLabs and print AGENT_PHONE_NUMBER_ID.

Usage:
    python connect_exotel.py

Reads these from .env (get them from your Exotel dashboard; keep them secret):
    EXOTEL_PHONE_NUMBER   the number in E.164, e.g. +918012345678
    EXOTEL_ACCOUNT_SID, EXOTEL_API_KEY, EXOTEL_API_TOKEN
    EXOTEL_SUBDOMAIN      api.in.exotel.com (India) or api.exotel.com
    EXOTEL_APP_ID         the applet / app id used for the voice connect flow
Needs ELEVENLABS_API_KEY and AGENT_ID too. Put the printed id in .env as AGENT_PHONE_NUMBER_ID.
Exotel/ElevenLabs may require extra setup on the Exotel side; confirm with Exotel support.
"""
import os
import sys

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs

load_dotenv()

need = ["ELEVENLABS_API_KEY", "AGENT_ID", "EXOTEL_PHONE_NUMBER", "EXOTEL_ACCOUNT_SID",
        "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_SUBDOMAIN", "EXOTEL_APP_ID"]
missing = [k for k in need if not os.getenv(k)]
if missing:
    sys.exit("Missing in .env: " + ", ".join(missing))

client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
resp = client.conversational_ai.phone_numbers.create(request={
    "provider": "exotel",
    "phone_number": os.environ["EXOTEL_PHONE_NUMBER"],
    "label": "Robofest caller",
    "agent_id": os.environ["AGENT_ID"],
    "account_sid": os.environ["EXOTEL_ACCOUNT_SID"],
    "api_key": os.environ["EXOTEL_API_KEY"],
    "api_token": os.environ["EXOTEL_API_TOKEN"],
    "api_subdomain": os.environ["EXOTEL_SUBDOMAIN"],
    "app_id": os.environ["EXOTEL_APP_ID"],
})
print("Connected. AGENT_PHONE_NUMBER_ID =", resp.phone_number_id)
