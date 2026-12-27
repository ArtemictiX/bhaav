import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import app
from app import ratelimit
from app.sarvam import samvaad as voice
from app.sarvam.samvaad_prompts import Scenario, briefing
from scripts.voice_allowance import provision

URL = "/api/sahaayak/voice"
ORIGIN = {"origin": "http://localhost:5173"}
CHOICE = {"sector": "garage", "language": "Hinglish", "play": "desk"}


@pytest.fixture
def local(tmp_path, monkeypatch):
    path = tmp_path / "limit.sqlite3"
    provision(path, 2)
    settings = Settings(_env_file=None, bhaav_mode="live", sarvam_api_key="offline-test",
                        sarvam_voice_agent_api_key="offline-voice-test", sarvam_voice_agent_org_id="test",
                        sarvam_voice_agent_app_id="test", sarvam_voice_agent_workspace_id="test",
                        samvaad_enabled=True, samvaad_session_limit=3, samvaad_ledger=path,
                        max_daily_provider_calls=3, max_daily_spend_paise=10_000, max_daily_live_requests=5,
                        require_https_origins=False, cors_origins="http://localhost:5173")
    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: settings)
    monkeypatch.setattr(voice, "find_spec", lambda name: True)
    monkeypatch.setattr(voice, "_agent", lambda *args: pytest.fail("Unexpected provider setup"))
    ratelimit.reset_rate_limits()
    yield settings
    ratelimit.reset_rate_limits()


def client():
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 3412),
                      headers={"host": "localhost"})


@pytest.mark.parametrize("language", ["English", "Hindi", "Hinglish"])
@pytest.mark.parametrize("sector", ["garage", "hospital", "landlord", "contractor", "import", "export",
                                    "general", "electrician", "electronics", "home_service", "pharmacy",
                                    "retail", "lab", "caterer"])
def test_question_library_and_role(sector, language):
    data = client().get("/api/sahaayak/questions", params={"language": language, "sector": sector}).json()
    assert len(data["lines"]) == 7
    assert "₹" not in str(data)
    for play, other in [("desk", "customer"), ("customer", "desk")]:
        context = briefing(Scenario(language=language, sector=sector, play=play))
        assert data["lines"][0][other] in context["allowed_replies"]
        assert data["lines"][0][play] not in context["allowed_replies"]


@pytest.mark.parametrize("field,value", [
    ("samvaad_enabled", False), ("bhaav_mode", "fixture"), ("samvaad_session_limit", 0),
    ("max_daily_provider_calls", 0), ("require_https_origins", True),
    ("sarvam_voice_agent_api_key", None), ("sarvam_voice_agent_workspace_id", ""),
    ("sarvam_voice_agent_app_id", ""), ("sarvam_voice_agent_org_id", ""), ("samvaad_ledger", None),
])
def test_private_default(local, field, value):
    setattr(local, field, value)
    assert not voice.voice_available(local)
    with pytest.raises(WebSocketDisconnect):
        with client().websocket_connect(URL, headers=ORIGIN):
            pytest.fail("Must refuse before accept")


def test_origin_and_invalid_scene_never_bill(local):
    for headers in ({}, {"origin": "https://other.invalid"}, {**ORIGIN, "x-forwarded-for": "127.0.0.1"}):
        with pytest.raises(WebSocketDisconnect):
            with client().websocket_connect(URL, headers=headers):
                pytest.fail("Unexpected socket")
    with client().websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json({**CHOICE, "amount": "400"})
        assert ws.receive()["type"] == "websocket.close"
    assert voice._reserve(local, spend=True)
    assert voice._reserve(local, spend=True)


def test_budget_survives_races_and_process_counter_reset(local):
    with ThreadPoolExecutor(max_workers=6) as pool:
        wins = list(pool.map(lambda _: voice._reserve(local, spend=True), range(14)))
    assert sum(wins) == 2
    with pytest.raises(FileExistsError):
        provision(local.samvaad_ledger, 2)
    ratelimit.reset_rate_limits()
    assert not voice.voice_available(local)
    assert not voice._reserve(local.model_copy(), spend=True)
    local.samvaad_ledger.write_bytes(b"damaged")
    assert not voice._reserve(local, spend=True)


class Fake:
    def __init__(self, gate):
        self.gate = gate
        self.stopped = False

    async def start(self):
        pass

    async def wait_for_connect(self, timeout):
        return True

    async def wait_for_disconnect(self):
        await asyncio.Event().wait()

    async def send_audio(self, data):
        await self.gate.transcript(NS(role=NS(value="bot"), content=self.gate.opening))
        await self.gate.chunk(NS(status=NS(value="completed"), sample_rate=16000,
                                 audio_base64=base64.b64encode(data)))
        await self.gate.event(NS(type=NS(value="server.event.user_interrupt")))

    async def stop(self):
        self.stopped = True


def test_headless_round_trip_and_cleanup(local, monkeypatch):
    agents = []

    def make(settings, scene, gate):
        agents.append(Fake(gate))
        return agents[-1]

    monkeypatch.setattr(voice, "_agent", make)
    with client().websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json(CHOICE)
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(b"abcd")
        assert ws.receive_json()["text"] == agents[0].gate.opening
        assert ws.receive_bytes() == b"abcd"
        assert ws.receive_json() == {"type": "interrupt"}
        ws.send_text("stop")
        assert ws.receive()["type"] == "websocket.close"
    assert agents[0].stopped


@pytest.mark.parametrize("case", ["amount", "unmatched", "interrupt", "invalid_audio", "foreign_rate"])
def test_unverified_audio_never_forwarded(case):
    async def check():
        gate = voice.ReplyGate(NS(), briefing(Scenario(**CHOICE)))
        bot = NS(value="bot")
        if case == "amount":
            await gate.transcript(NS(role=bot, content="I'll refund ₹400."))
        elif case == "unmatched":
            for _ in range(2):
                await gate.transcript(NS(role=bot, content=gate.opening))
        elif case == "interrupt":
            async def interrupt(payload):
                assert payload == {"type": "interrupt"}
            gate.ws.send_json = interrupt
            await gate.transcript(NS(role=bot, content=gate.opening))
            await gate.event(NS(type=NS(value="server.event.user_interrupt")))
        else:
            await gate.chunk(NS(sample_rate=8000 if case == "foreign_rate" else 16000,
                                status=NS(value="completed"), audio_base64="!"))
        assert gate.failed.is_set()

    asyncio.run(check())


def test_deadline_does_not_retry_or_refund(local, monkeypatch):
    monkeypatch.setattr(voice, "MAX_SECONDS", 0.1)
    agents = []

    def make(settings, scene, gate):
        agents.append(Fake(gate))
        return agents[-1]

    monkeypatch.setattr(voice, "_agent", make)
    for _ in range(2):
        with client().websocket_connect(URL, headers=ORIGIN) as ws:
            ws.send_json(CHOICE)
            assert ws.receive_json()["type"] == "ready"
            assert ws.receive()["type"] == "websocket.close"
    assert all(a.stopped for a in agents) and len(agents) == 2
    assert not voice.voice_available(local)


def test_pinned_sdk_config_without_connecting(local, monkeypatch):
    sdk = pytest.importorskip("sarvam_conv_ai_sdk")
    scene = Scenario(**CHOICE)
    gate = voice.ReplyGate(NS(), briefing(scene))
    monkeypatch.undo()
    agent = voice._agent(local, scene, gate)
    assert isinstance(agent, sdk.AsyncSamvaadAgent)
    assert agent.config.sample_rate == 16000 and agent.config.initial_language_name.value == "Hindi"
    assert agent.config.agent_variables["speaking_style"] == "Hinglish"
    assert agent.config.initial_bot_message == gate.opening


@pytest.mark.parametrize("value", [0, 11, -1])
def test_provision_requires_explicit_small_budget(tmp_path, value):
    path = tmp_path / "budget.sqlite3"
    with pytest.raises(ValueError):
        provision(path, value)
    assert not path.exists()


def test_sdk_wait_failure_closes_cleanly(local, monkeypatch):
    class Slow(Fake):
        async def wait_for_connect(self, timeout):
            return False
    agent = Slow(None)
    monkeypatch.setattr(voice, "_agent", lambda *args: agent)
    with client().websocket_connect(URL, headers=ORIGIN) as ws:
        ws.send_json(CHOICE)
        assert ws.receive()["code"] == 1011
    assert agent.stopped


def test_pilot_does_not_allow_live_protocol_over_proxy(local):
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect(URL, headers=ORIGIN):
            pytest.fail("Non-local connection was accepted")


def test_questions_never_include_private_ledger_data():
    payload = client().get("/api/sahaayak/questions?sector=garage&language=Hindi").json()
    assert set(payload) == {"intro", "clarify", "lines"}
    assert "एआई" in payload["intro"]
    assert all(len(row) == 3 and set(row) == {"topic", "customer", "desk"} for row in payload["lines"])


@pytest.mark.parametrize("case", ["approved", "money", "no_user", "unmatched", "wrong_rate", "mixed_rate", "early_interrupt"])
def test_live_call_sequence_without_greeting_transcript(case):
    from unittest.mock import AsyncMock

    async def replay():
        ws = NS(send_json=AsyncMock(), send_bytes=AsyncMock())
        variables = briefing(Scenario(sector="general", language="English", play="customer"))
        gate = voice.ReplyGate(ws, variables)

        async def packet(data=b"", rate=16000):
            await gate.chunk(NS(status=NS(value="pending" if data else "completed"),
                                format=NS(value="audio/wav"), sample_rate=rate if data else None,
                                audio_base64=base64.b64encode(data)))

        interrupt = NS(type=NS(value="server.event.user_interrupt"))
        await packet(bytes(1600), 8000)
        await packet(b"unverified greeting!")
        if case == "early_interrupt":
            await gate.event(interrupt)
        await packet()
        await packet(bytes(60800))
        await gate.event(interrupt)
        await packet()
        ws.send_bytes.assert_not_awaited()
        assert gate.started and not gate.failed.is_set()
        if case != "no_user":
            await gate.transcript(NS(role=NS(value="user"), content="What does this fee cover?"))
        line = variables["allowed_replies"].splitlines()[0]
        if case != "unmatched":
            await gate.transcript(NS(role=NS(value="bot"), content="Refund ₹400" if case == "money" else line))
        pcm = b"ab" * 48800
        await packet(pcm, 8000 if case == "wrong_rate" else 16000)
        if case == "mixed_rate":
            await packet(b"cd", 8000)
        await packet()
        if case in {"approved", "early_interrupt"}:
            assert not gate.failed.is_set()
            ws.send_bytes.assert_awaited_once_with(pcm)
        else:
            assert gate.failed.is_set()
            ws.send_bytes.assert_not_awaited()

    asyncio.run(replay())


@pytest.mark.parametrize("case", ["resume", "no_boundary", "no_new_input", "invented", "speech_at_8k"])
def test_interrupt_discards_partial_audio_and_demands_new_turn(case):
    from unittest.mock import AsyncMock

    async def replay():
        ws = NS(send_json=AsyncMock(), send_bytes=AsyncMock())
        variables = briefing(Scenario(sector="general", language="Hindi", play="customer"))
        gate = voice.ReplyGate(ws, variables)
        gate.started = True
        user = NS(role=NS(value="user"), content="कृपया बताइए")
        bot = NS(role=NS(value="bot"), content=variables["allowed_replies"].splitlines()[0])

        async def send(data=b"", rate=16000):
            await gate.chunk(NS(status=NS(value="pending" if data else "completed"),
                                sample_rate=rate if data else None, audio_base64=base64.b64encode(data)))

        await gate.transcript(user)
        await gate.transcript(bot)
        await send(b"old1")
        await gate.event(NS(type=NS(value="server.event.user_interrupt")))
        await send(b"tail")
        if case != "no_boundary":
            await send()
        if case != "no_new_input":
            await gate.transcript(user)
        if case == "invented":
            bot.content = "आपको चार सौ रुपये मिलेंगे"
        await gate.transcript(bot)
        await send(b"new1", 8000 if case == "speech_at_8k" else 16000)
        await send()
        if case == "resume":
            assert not gate.failed.is_set()
            ws.send_bytes.assert_awaited_once_with(b"new1")
        else:
            assert gate.failed.is_set()
            ws.send_bytes.assert_not_awaited()

    asyncio.run(replay())
