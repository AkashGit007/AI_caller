import os

from dotenv import load_dotenv

load_dotenv()

ADMIN_KEY = os.getenv("ADMIN_KEY", "")                       # protects /campaign, /stats, /dashboard
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
ELEVENLABS_BASE_URL = os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io")
# India data residency alternative: https://api.in.residency.elevenlabs.io
AGENT_ID = os.getenv("AGENT_ID", "")                         # printed by create_agent.py
AGENT_PHONE_NUMBER_ID = os.getenv("AGENT_PHONE_NUMBER_ID", "")  # the Exotel number you add in ElevenLabs
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")            # from the ElevenLabs webhook settings
DB_PATH = os.getenv("DB_PATH", "data/leads.db")
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "2"))      # start tiny; raise after the pilot
# Safety default: nothing is dialled unless you explicitly set DRY_RUN=false
DRY_RUN = os.getenv("DRY_RUN", "true").lower() != "false"

# Automatic dialing loop (only runs if you press /campaign/start; nothing dials while DRY_RUN=true)
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "15"))          # how often the loop tops up lines
DAILY_CALL_CAP = int(os.getenv("DAILY_CALL_CAP", "700"))     # hard stop for calls started per day

# Sending the details people asked for (app/notifier.py). Dry run unless exactly "false".
NOTIFY_DRY_RUN = os.getenv("NOTIFY_DRY_RUN", "true").lower() != "false"
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")            # e.g. "Novatech Robo <info@robofestindia.com>"
