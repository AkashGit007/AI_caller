"""Push the current prompt and settings to the EXISTING ElevenLabs agent.

Use this after editing system_prompt.md, the first messages or app/agent_config.py. The agent's
prompt is only read when it is created or updated, so editing the file alone changes nothing live.

Usage:
    python update_agent.py              # update prompt, first message, languages, tools, data fields
    python update_agent.py --kb         # also re-upload knowledge/robofest_facts.md and attach it
    python update_agent.py --kb-id ID   # attach a knowledge document you already uploaded (no new upload)

Needs ELEVENLABS_API_KEY and AGENT_ID in .env. VOICE_ID / TTS_MODEL are applied only if set in .env,
so a voice you chose in the dashboard is not overwritten by the sample voice.
"""
import argparse
import os
import sys

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs
from elevenlabs.core.api_error import ApiError

load_dotenv()

from app import agent_config  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--kb", action="store_true", help="re-upload the knowledge file and attach it")
ap.add_argument("--kb-id", help="attach this already-uploaded knowledge document id instead of uploading")
args = ap.parse_args()

agent_id = os.getenv("AGENT_ID")
if not agent_id or not os.getenv("ELEVENLABS_API_KEY"):
    sys.exit("Set ELEVENLABS_API_KEY and AGENT_ID in .env first.")

client = ElevenLabs(api_key=os.getenv("ELEVENLABS_API_KEY"))
current = client.conversational_ai.agents.get(agent_id=agent_id)

conv = agent_config.conversation_config()
if not os.getenv("VOICE_ID"):
    conv.pop("tts")                       # keep whatever voice is set in the dashboard
elif not os.getenv("TTS_MODEL"):
    conv["tts"].pop("model_id")

if args.kb:
    kb_file = agent_config.KNOWLEDGE_FILE
    with open(kb_file, "rb") as fh:
        doc = client.conversational_ai.knowledge_base.documents.create_from_file(
            file=(kb_file.name, fh, "text/markdown"), name="Robofest India approved facts")
    conv["agent"]["prompt"]["knowledge_base"] = [{"type": "file", "name": doc.name, "id": doc.id}]
    print("Uploaded knowledge document:", doc.id)
elif args.kb_id:
    conv["agent"]["prompt"]["knowledge_base"] = [
        {"type": "file", "name": "Robofest India approved facts", "id": args.kb_id}]
    print("Attaching existing knowledge document:", args.kb_id)

settings = agent_config.platform_settings()
analysis_items = getattr(getattr(current, "platform_settings", None), "analysis_items", None)
if analysis_items is not None:
    print("Note: this agent already uses the newer 'analysis items' for data collection. The six "
          "fields from app/agent_config.py are applied the older way; check Agent > Analysis in the "
          "dashboard that outcome, callback_time, contact_name, language_used, notify_channel and "
          "notify_contact all appear.")

try:
    client.conversational_ai.agents.update(
        agent_id=agent_id, conversation_config=conv, platform_settings=settings)
except ApiError as exc:
    text = str(exc.body)
    if exc.status_code == 400 and ("data_collection" in text or "analysis" in text):
        # Newer agents keep data collection as separate "analysis items" that the API cannot create.
        client.conversational_ai.agents.update(agent_id=agent_id, conversation_config=conv)
        print("Updated everything EXCEPT the data-collection fields (ElevenLabs refused them for this agent).")
        print("Add these six by hand: Agent > Analysis > Data collection:")
        for name, spec in agent_config.DATA_COLLECTION.items():
            print(f"  - {name}" + (f"  (allowed values: {', '.join(spec['enum'])})" if "enum" in spec else ""))
        print("Their descriptions are in app/agent_config.py (DATA_COLLECTION).")
        sys.exit(0)
    raise
print("Agent", agent_id, "updated.")
