"""Local-only, separately armed Voice Agents pilot. No ledger, transcript or key in client setup."""
import asyncio
import base64
from contextlib import closing, suppress
from importlib.util import find_spec
from ipaddress import ip_address
import logging
import re
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.config import Settings, get_settings
from app.ratelimit import check_and_increment_upload, live_concurrency_guard, provider_timeout
from app.sarvam.samvaad_prompts import Language, Scenario, Sector, briefing, phrases

router = APIRouter(prefix="/api/sahaayak")
MAX_SECONDS = 45
MAX_INPUT_BYTES = MAX_SECONDS * 32000
MAX_REPLY_BYTES = 32000 * 12


@router.get("/questions")
def questions(sector: Sector, language: Language) -> dict:
    return phrases(Scenario(sector=sector, language=language, play="customer"))


def _ledger_path(settings: Settings) -> Path | None:
    path = settings.samvaad_ledger
    if not path or not path.is_absolute() or not path.is_file():
        return None
    resolved = path.resolve()
    return None if resolved.is_relative_to(Path(__file__).resolve().parents[3]) else resolved


def _reserve(settings: Settings, *, spend: bool) -> bool:
    """One non-renewing allowance, shared across processes. Never create or reset on boot."""
    try:
        path = _ledger_path(settings)
        if not path:
            return False
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0.2)) as db:
            with db:
                if spend:
                    db.execute("BEGIN IMMEDIATE")
                rows = db.execute("SELECT used, ceiling FROM voice_allowance").fetchall()
                if len(rows) != 1:
                    return False
                used, ceiling = rows[0]
                if type(used) is not int or type(ceiling) is not int or not (
                    0 <= used < min(ceiling, settings.samvaad_session_limit)
                ):
                    return False
                if spend:
                    db.execute("UPDATE voice_allowance SET used = used + 1")
                return True
    except (OSError, sqlite3.Error, ValueError):
        return False


def voice_available(settings: Settings) -> bool:
    return bool(
        settings.bhaav_mode == "live" and settings.samvaad_enabled and not settings.require_https_origins
        and settings.key_configured and settings.samvaad_session_limit > 0
        and min(settings.max_daily_provider_calls, settings.max_daily_live_requests) > 0
        and settings.sarvam_voice_agent_api_key and settings.sarvam_voice_agent_api_key.get_secret_value().strip()
        and all(s.strip() for s in (settings.sarvam_voice_agent_org_id,
                                    settings.sarvam_voice_agent_workspace_id, settings.sarvam_voice_agent_app_id))
        and find_spec("sarvam_conv_ai_sdk") and _reserve(settings, spend=False)
    )


def _local(ws: WebSocket, settings: Settings) -> bool:
    origin = ws.headers.get("origin", "")
    hosts = {"localhost", "127.0.0.1", "::1"}
    try:
        return bool(ws.client and ip_address(ws.client.host).is_loopback
                    and ws.url.hostname in hosts and origin in settings.cors_origins_list
                    and urlsplit(origin).hostname in hosts and urlsplit(origin).scheme in {"http", "https"}
                    and not any(k in ws.headers for k in ("forwarded", "x-forwarded-for", "x-real-ip")))
    except ValueError:
        return False


def _canonical(line: str) -> str:
    return " ".join(re.sub(r"[,;.!?।…]", " ", line.casefold().replace("’", "'")).split())


_ACKS = ("I see", "I understand", "Of course", "Sure", "Thanks", "Sorry", "Okay", "अच्छा", "ठीक है", "जी", "समझ गया", "जी बिल्कुल")


def safe_turn(text: str, allowed: dict[str, str]) -> bool:
    """Accept a brief acknowledgement and up to two role-specific clauses in any order.

    Every word has to match. A blacklist of currency symbols misses spoken number words.
    """
    if len(text) > 360 or any(c.isnumeric() for c in text):
        return False
    key = _canonical(text)
    candidates = [key]
    for ack in _ACKS:
        prefix = _canonical(ack) + " "
        if key.startswith(prefix):
            candidates.append(key[len(prefix):])
    for phrase in candidates:
        if phrase in allowed:
            return True
        for first in allowed:
            if phrase.startswith(first + " "):
                rest = phrase[len(first) + 1:]
                if rest in allowed and rest != first:
                    return True
    return False


class ReplyGate:
    """Pair one final bot transcript with one complete PCM turn. Fail closed on ambiguity."""
    def __init__(self, ws: WebSocket, variables: dict[str, str]):
        self.ws = ws
        self.opening = variables["opening"]
        self.allowed = {_canonical(s): s for s in variables["allowed_replies"].splitlines()}
        self.audio = bytearray()
        self.user_turn = False
        self.draining = False
        self.complete = False
        self.line: str | None = None
        self.started = False
        self.failed = asyncio.Event()
        self.lock = asyncio.Lock()

    async def transcript(self, msg):
        if msg.role.value == "user":
            async with self.lock:
                if self.line or self.complete or any(self.audio):
                    self.failed.set()
                elif msg.content.strip():
                    self.user_turn = True
                    await self.ws.send_json({"type": "processing"})
            return
        if msg.role.value != "bot":
            return
        async with self.lock:
            if self.line is not None or self.draining:
                self.failed.set()
                return
            if not self.started:
                if _canonical(msg.content) == _canonical(self.opening):
                    self.line = self.opening
            elif self.user_turn and safe_turn(msg.content, self.allowed):
                self.line = msg.content.strip()
            if not self.line:
                self.failed.set()
                return
            await self._flush()

    async def chunk(self, msg):
        async with self.lock:
            if self.failed.is_set():
                return
            if self.complete or msg.sample_rate not in (None, 8000, 16000) or msg.status.value == "failed":
                self.failed.set()
                return
            if self.draining:
                # Discard the interrupted tail through its end marker. A new bot
                # transcript before this boundary is ambiguous and fails closed.
                if msg.status.value == "completed":
                    self.draining = False
                return
            try:
                part = base64.b64decode(msg.audio_base64, validate=True)
            except ValueError:
                self.failed.set()
                return
            # CALL may prime the stream with 8 kHz silence before 16 kHz PCM.
            # Drop only silent padding. Never infer a speech rate from network speed.
            if (msg.sample_rate == 8000 and not self.audio and len(part) <= 1600
                    and msg.status.value == "pending" and not any(part)):
                return
            if (len(self.audio) + len(part) > MAX_REPLY_BYTES or
                    (part and msg.sample_rate != 16000 and not (self.audio and msg.sample_rate is None))):
                self.failed.set()
                return
            self.audio.extend(part)
            self.complete = msg.status.value == "completed"
            if self.complete and not any(self.audio) and not self.line:
                # The runtime emits completed blocks of silence between turns.
                self.audio.clear()
                self.complete = False
                return
            if self.complete and not self.started and not self.line and not self.user_turn:
                self.audio.clear()
                self.complete = False
                self.started = True
                return
            if self.started and not self.line and any(part):
                self.failed.set()
                return
            await self._flush()

    async def _flush(self):
        if not self.line or not self.complete or self.failed.is_set():
            return
        if not self.audio or len(self.audio) % 2 or self.audio.startswith(b"RIFF"):
            self.failed.set()
            return
        try:
            await self.ws.send_json({"type": "reply", "text": self.line})
            await self.ws.send_bytes(bytes(self.audio))
        except Exception:
            self.failed.set()
        self.started = True
        self.user_turn = False
        self.audio.clear()
        self.line = None
        self.complete = False

    async def event(self, msg):
        if msg.type.value == "server.event.user_interrupt":
            async with self.lock:
                # No SDK turn IDs. Discard an interrupted partial pair rather than cross-pairing it.
                if self.started and self.audio and self.line and not self.complete:
                    self.audio.clear()
                    self.line = None
                    self.draining = True
                elif not self.started and not self.line:
                    # An interrupted, untranscribed greeting must never be played.
                    self.audio.clear()
                    self.started = True
                elif any(self.audio) or self.line or self.complete:
                    self.failed.set()
                self.user_turn = False
                await self.ws.send_json({"type": "interrupt"})


def _agent(settings: Settings, scene: Scenario, gate: ReplyGate):
    # Lazy optional dependency. The SDK can log signed URLs and raw transcripts on errors.
    from sarvam_conv_ai_sdk import AsyncSamvaadAgent, InteractionConfig, InteractionType
    from sarvam_conv_ai_sdk.messages.types import UserIdentifierType
    from sarvam_conv_ai_sdk.tool import SarvamToolLanguageName as LanguageName

    logging.getLogger("sarvam_conv_ai_sdk.conversation").disabled = True
    variables = briefing(scene)
    config = InteractionConfig(
        org_id=settings.sarvam_voice_agent_org_id, workspace_id=settings.sarvam_voice_agent_workspace_id,
        app_id=settings.sarvam_voice_agent_app_id, user_identifier_type=UserIdentifierType.CUSTOM,
        user_identifier=secrets.token_hex(16), interaction_type=InteractionType.CALL, sample_rate=16000,
        initial_language_name=LanguageName.ENGLISH if scene.language == "English" else LanguageName.HINDI,
        initial_bot_message=variables["opening"], agent_variables=variables,
    )
    return AsyncSamvaadAgent(api_key=settings.sarvam_voice_agent_api_key, config=config,
                             transcript_callback=gate.transcript, audio_callback=gate.chunk,
                             event_callback=gate.event)


async def _stream(ws: WebSocket, agent, gate: ReplyGate):
    ready = asyncio.Event()

    async def upstream():
        total = 0
        while True:
            packet = await ws.receive()
            frame = packet.get("bytes")
            if not ready.is_set() or not frame or len(frame) > 4096 or len(frame) % 2:
                return
            total += len(frame)
            if total > MAX_INPUT_BYTES:
                return
            await agent.send_audio(frame)

    async def connect():
        async with asyncio.timeout(9):
            await agent.start()
            if not await agent.wait_for_connect(timeout=5):
                raise TimeoutError
        ready.set()
        await ws.send_json({"type": "ready", "seconds": MAX_SECONDS, "opening": gate.opening})
        await agent.wait_for_disconnect()

    tasks = [asyncio.create_task(coro) for coro in (upstream(), connect(), gate.failed.wait())]
    try:
        async with asyncio.timeout(MAX_SECONDS):
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if gate.failed.is_set():
                raise ValueError
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.wait_for(agent.stop(), timeout=2)


@router.websocket("/voice")
async def voice(ws: WebSocket):
    settings = get_settings()
    if not _local(ws, settings) or not voice_available(settings):
        await ws.close(code=1008)
        return
    await ws.accept()
    code = 1000
    try:
        raw = await asyncio.wait_for(ws.receive_text(), timeout=4)
        if len(raw) > 512:
            raise ValueError
        scene = Scenario.model_validate_json(raw)
        gate = ReplyGate(ws, briefing(scene))
        with live_concurrency_guard(ws):
            check_and_increment_upload(ws, action="interaction")
            agent = _agent(settings, scene, gate)
            provider_timeout(9, operation="samvaad", mode="samvaad-v1")
            if not await asyncio.to_thread(_reserve, settings, spend=True):
                raise HTTPException(429)
            await _stream(ws, agent, gate)
    except WebSocketDisconnect:
        return
    except HTTPException:
        code = 1008
    except Exception:
        # Do not propagate transcripts, provider exceptions, or signed connection details.
        code = 1011
    finally:
        with suppress(RuntimeError, OSError, WebSocketDisconnect):
            await ws.close(code=code)
