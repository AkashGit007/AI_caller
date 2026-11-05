import asyncio
import time
from datetime import datetime

import pytest

from app import config, dialer, scheduler
from app.leads_db import IST, connect, import_csv


def at(hour):
    return datetime(2026, 10, 27, hour, 0, tzinfo=IST)


def test_greeting_matches_time_of_day():
    assert dialer.greeting_for(at(9)) == "Hello, good morning!"
    assert dialer.greeting_for(at(11)) == "Hello, good morning!"
    assert dialer.greeting_for(at(12)) == "Hello, good afternoon!"
    assert dialer.greeting_for(at(16)) == "Hello, good afternoon!"
    assert dialer.greeting_for(at(17)) == "Hello, good evening!"
    assert dialer.greeting_for(at(19)) == "Hello, good evening!"


def test_school_name_is_tidied_for_speech():
    assert dialer.clean_school_name("Kendriya Vidyalaya,") == "Kendriya Vidyalaya"
    assert dialer.clean_school_name("  Sos   Tibetan  Childrens Village ") == "Sos Tibetan Childrens Village"
    assert dialer.clean_school_name("") == "your school"
    assert dialer.clean_school_name(None) == "your school"
    assert len(dialer.clean_school_name("A" * 300)) == 80


def test_payload_carries_dynamic_variables(monkeypatch):
    monkeypatch.setattr(config, "AGENT_ID", "agent_1")
    monkeypatch.setattr(config, "AGENT_PHONE_NUMBER_ID", "phnum_1")
    lead = {"phone": "+919876543210", "institution_name": "Sample Public School,"}
    p = dialer.build_payload(lead, now=at(10))
    assert p["agent_id"] == "agent_1" and p["agent_phone_number_id"] == "phnum_1"
    assert p["to_number"] == "+919876543210"
    assert p["conversation_initiation_client_data"]["dynamic_variables"] == {
        "school_name": "Sample Public School", "greeting": "Hello, good morning!"}


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._body


def test_place_call_returns_conversation_id(monkeypatch):
    monkeypatch.setattr(config, 'DRY_RUN', False)
    import httpx
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, headers=headers, json=json)
        return FakeResponse({"success": True, "conversation_id": "conv_9"})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(config, "ELEVENLABS_API_KEY", "key")
    lead = {"phone": "+919876543210", "institution_name": "Sample Public School"}
    assert dialer.place_call(lead) == "conv_9"
    assert seen["url"].endswith("/v1/convai/exotel/outbound-call")
    assert seen["headers"] == {"xi-api-key": "key"}


def test_place_call_fails_loudly_when_no_call_started(monkeypatch):
    monkeypatch.setattr(config, 'DRY_RUN', False)
    import httpx
    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakeResponse({"success": False, "message": "no"}))
    with pytest.raises(RuntimeError):
        dialer.place_call({"phone": "+919876543210", "institution_name": "X"})
    monkeypatch.setattr(httpx, "post", lambda *a, **k: FakeResponse({}, status=500))
    with pytest.raises(RuntimeError):
        dialer.place_call({"phone": "+919876543210", "institution_name": "X"})


def test_scheduler_tick_uses_config_and_remembers_result(tmp_path, monkeypatch):
    calls = {}

    def fake_run_once(conn, dial, **kw):
        calls.update(kw)
        return {"selected": 0}

    monkeypatch.setattr(scheduler, "run_once", fake_run_once)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "s.db"))
    monkeypatch.setattr(config, "DRY_RUN", True)
    monkeypatch.setattr(config, "MAX_CONCURRENT", 3)
    monkeypatch.setattr(config, "DAILY_CALL_CAP", 50)
    d = scheduler.Dialer()
    assert d.tick() == {"selected": 0} and d.last == {"selected": 0}
    assert calls["dry_run"] is True and calls["max_concurrent"] == 3 and calls["daily_cap"] == 50


def test_scheduler_loop_starts_stops_and_survives_errors(tmp_path, monkeypatch):
    ticks = []

    def flaky_run_once(conn, dial, **kw):
        ticks.append(1)
        if len(ticks) == 1:
            raise RuntimeError("api down")           # first tick fails, loop must keep going
        return {"selected": 0}

    monkeypatch.setattr(scheduler, "run_once", flaky_run_once)
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "s.db"))
    monkeypatch.setattr(config, "TICK_SECONDS", 0.01)

    async def wait_for(condition, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if condition():
                return True
            await asyncio.sleep(0.01)
        return False

    async def scenario():
        d = scheduler.Dialer()
        assert not d.running
        d.start()
        d.start()                                    # starting twice must not create two loops
        ok = await wait_for(lambda: d.last == {"selected": 0})
        assert ok, f"loop did not recover: ticks={len(ticks)} last={d.last}"
        assert d.running and len(ticks) >= 2
        d.stop()
        assert await wait_for(lambda: not d.running)

    asyncio.run(scenario())



def test_place_call_refuses_when_dry_run_enabled(monkeypatch):
    import httpx

    monkeypatch.setattr(config, "DRY_RUN", True)

    def forbidden_post(*args, **kwargs):
        raise AssertionError("HTTP request must not be sent in dry-run mode")

    monkeypatch.setattr(httpx, "post", forbidden_post)

    with pytest.raises(RuntimeError, match="DRY_RUN=true"):
        dialer.place_call({
            "phone": "+919876543210",
            "institution_name": "Sample Public School"
        })
