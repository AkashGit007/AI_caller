"""Create the RoboFest voice agent on ElevenLabs (run once).

Usage:
    python create_agent.py

Needs ELEVENLABS_API_KEY (and ideally VOICE_ID) in .env. Everything the agent needs is set here
and in app/agent_config.py: prompt, first message, the end_call and voicemail tools, and the six data-collection fields. It also uploads the knowledge file.
It prints the agent id: put it in .env as AGENT_ID.

If the agent already exists, run update_agent.py instead (it changes the existing agent in place).
"""
import os

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs

load_dotenv()

from app import agent_config  # noqa: E402  (after load_dotenv so VOICE_ID / TTS_MODEL are read)

client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))

conv = agent_config.conversation_config()

# Upload the approved facts file and attach it to the agent in one go.
kb_file = agent_config.KNOWLEDGE_FILE
with open(kb_file, "rb") as fh:
    doc = client.conversational_ai.knowledge_base.documents.create_from_file(
        file=(kb_file.name, fh, "text/markdown"), name="Robofest India approved facts")
conv["agent"]["prompt"]["knowledge_base"] = [
    {"type": "file", "name": doc.name, "id": doc.id}]

response = client.conversational_ai.agents.create(
    name="Robofest India caller",
    tags=["robofest"],
    conversation_config=conv,
    platform_settings=agent_config.platform_settings(),
)

print("Agent created with ID:", response.agent_id)
print("Knowledge base document:", doc.id)
