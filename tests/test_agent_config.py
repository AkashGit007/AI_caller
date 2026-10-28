import re

from app import agent_config
from app.outcomes import SYNONYMS


def used_variables(text):
    return set(re.findall(r"\{\{\s*(\w+)\s*\}\}", text))


def test_every_dynamic_variable_has_a_placeholder():
    """A missing variable makes ElevenLabs refuse to start a conversation."""
    cfg = agent_config.conversation_config()
    texts = [agent_config.read_prompt(), cfg["agent"]["first_message"]]
    placeholders = set(cfg["agent"]["dynamic_variables"]["dynamic_variable_placeholders"])
    for t in texts:
        assert used_variables(t) <= placeholders


def test_dialer_sends_every_variable_the_agent_uses():
    from app.dialer import build_payload
    sent = set(build_payload({"phone": "+919876543210", "institution_name": "X"})
               ["conversation_initiation_client_data"]["dynamic_variables"])
    assert set(agent_config.DYNAMIC_VARIABLE_PLACEHOLDERS) == sent


def test_agent_is_english_only():
    cfg = agent_config.conversation_config()
    assert cfg["agent"]["language"] == "en"
    assert "language_presets" not in cfg
    tools = cfg["agent"]["prompt"]["built_in_tools"]
    assert "language_detection" not in tools                 # no switching to another language
    assert {"end_call", "voicemail_detection"} <= set(tools)  # but it can still hang up


def test_prompt_says_english_only_and_offers_a_callback():
    prompt = agent_config.read_prompt()
    assert "only English" in prompt and "call them back" in prompt
    assert "Match their language" not in prompt


def test_data_collection_matches_what_the_webhook_reads():
    fields = set(agent_config.DATA_COLLECTION)
    assert fields == {"outcome", "callback_time", "contact_name", "language_used",
                      "notify_channel", "notify_contact"}
    # every outcome the agent may report is understood by app/outcomes.py
    for o in agent_config.OUTCOMES:
        assert o in SYNONYMS
    assert agent_config.DATA_COLLECTION["outcome"]["enum"] == agent_config.OUTCOMES


def test_payloads_are_accepted_by_the_sdk_models():
    from elevenlabs.types import AgentPlatformSettingsRequestModel, ConversationalConfig
    ConversationalConfig(**agent_config.conversation_config())
    ps = AgentPlatformSettingsRequestModel(**agent_config.platform_settings())
    assert set(ps.data_collection) == set(agent_config.DATA_COLLECTION)


def test_voice_and_model_follow_env(monkeypatch):
    monkeypatch.setenv("VOICE_ID", "voice_x")
    monkeypatch.setenv("TTS_MODEL", "eleven_flash_v2_5")
    tts = agent_config.conversation_config()["tts"]
    assert tts == {"voice_id": "voice_x", "model_id": "eleven_flash_v2_5"}
