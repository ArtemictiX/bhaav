"""Sarvam Content Studio (zero-shot Voice Cloning) controlled self-voice verdict pilot.

Security & privacy design:
- Separately armed local pilot (CONTENT_STUDIO_ENABLED=true, live mode, loopback-only, non-HTTPS staging).
- Dubbing is intentionally held/disabled until retention & consent review completes.
- Zero disk spooling: JSON envelope streamed in memory strictly below Starlette's 1 MiB threshold.
- Exact EN/HI scripts only until regional translations can be previewed and bound before consent.
- Mono 16-bit PCM WAV validation only (actual PCM byte count, duration 3–20s, full-clip RMS).
- Expiring single-use server challenge + atomic per-take bound consent redemption (prevents replays).
- Server-rebuilt verified verdict with mandatory spoken AI disclosure; blocks inconclusive/conflicting math.
- Zero saved voice library profiles (uses ref_audio only, omits deprecated ref_text/voice_id).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import math
import secrets
import struct
from threading import Lock
import time
import wave

import httpx
from fastapi import HTTPException

from app.config import Settings, get_settings
from app.india_rules import audit_india_rules
from app.math_engine import audit_math, audit_totals, build_verdict_text
from app.sarvam.client import get_client, request_options
from app.sarvam.translate import SupportedLangCode
from app.schemas import (
    FamilyVoicePreviewResponse,
    FamilyVoiceRequest,
    FamilyVoiceResponse,
    Quote,
    TelemetryEvent,
)
from app.sectors import resolve_sector
from app.telemetry import make_event

MAX_FAMILY_VOICE_BODY_BYTES = 960 * 1024  # Strictly < 1 MiB to guarantee zero Starlette disk spooling
MAX_DECODED_AUDIO_BYTES = 700 * 1024
MIN_WAV_SECONDS = 3.0
MAX_WAV_SECONDS = 20.0
CHALLENGE_TTL_SECONDS = 300.0
MIN_RETURNED_MP3_BYTES = 512

DISCLOSURE_EN = "AI-generated voice summary from BHAAV."
DISCLOSURE_HI = "यह भाव द्वारा तैयार एआई आवाज़ सारांश है।"

PRIVACY_NOTICE = (
    "Your reference clip is sent to Sarvam AI only for this single zero-shot verdict synthesis and is "
    "not saved by BHAAV or added to a voice library. Sarvam documents that upstream retention depends on "
    "plan and deployment, and the SDK cache toggle may be ignored. Record only your own voice."
)

_ALLOWED_WAV_MIMES = {"audio/wav", "audio/x-wav"}

_challenges: dict[str, tuple[str, str, float]] = {}  # challenge_id -> (lang, script_sha256, expires_at)
_used_bindings: dict[str, float] = {}  # binding_hash -> expires_at
_state_lock = Lock()


def reset_used_bindings() -> None:
    with _state_lock:
        _challenges.clear()
        _used_bindings.clear()


def _prune_locked(now: float) -> None:
    expired_c = [k for k, (_, _, exp) in _challenges.items() if exp <= now]
    for k in expired_c:
        _challenges.pop(k, None)
    expired_b = [k for k, exp in _used_bindings.items() if exp <= now]
    for k in expired_b:
        _used_bindings.pop(k, None)


def _issue_challenge(lang: str, script_sha256: str) -> str:
    now = time.monotonic()
    cid = secrets.token_urlsafe(24)
    with _state_lock:
        _prune_locked(now)
        if len(_challenges) >= 256:
            oldest = min(_challenges.items(), key=lambda kv: kv[1][2])[0]
            _challenges.pop(oldest, None)
        _challenges[cid] = (lang, script_sha256, now + CHALLENGE_TTL_SECONDS)
    return cid


def _redeem_atomically(binding: str, challenge_id: str, lang: str, script_sha256: str) -> None:
    """Redeem the preview challenge and per-take consent together."""
    now = time.monotonic()
    with _state_lock:
        _prune_locked(now)
        if binding in _used_bindings:
            raise HTTPException(
                422,
                "This recording and consent were already used. Record a fresh take and re-confirm consent.",
            )
        entry = _challenges.get(challenge_id)
        if entry is None:
            raise HTTPException(422, "Preview session expired or was already used. Reopen preview and re-confirm.")
        c_lang, c_sha, exp = entry
        if exp <= now or c_lang != lang or c_sha != script_sha256:
            raise HTTPException(422, "Preview session does not match this script or language. Reopen preview.")
        if len(_used_bindings) >= 512:
            raise HTTPException(429, "Voice preview capacity reached. Try again later.")
        del _challenges[challenge_id]
        _used_bindings[binding] = now + CHALLENGE_TTL_SECONDS


def content_studio_live_available(settings: Settings) -> bool:
    """Controlled pilot gate: disabled by default and always disabled on public HTTPS staging."""
    return bool(
        settings.bhaav_mode == "live"
        and settings.key_configured
        and settings.content_studio_enabled
        and not settings.require_https_origins
        and min(settings.max_daily_live_requests, settings.max_daily_provider_calls) > 0
    )


def consent_binding_hash(lang: str, script_sha256: str, audio_sha256: str) -> str:
    """Bind affirmative self-voice consent to this exact language, verified script, and clip."""
    payload = f"bhaav-self-voice-v1:{lang}:{script_sha256}:{audio_sha256}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _build_verified_disclosed_script(quote: Quote, lang: SupportedLangCode) -> tuple[str, str]:
    """Rebuild deterministic verified verdict server-side with mandatory spoken AI disclosure.

    Blocks inconclusive, negative-review, discount-conflict, or conflicting-math quotes.
    Returns exact EN/HI script; non-EN/HI returns verified English preview only.
    """
    resolved, _ = resolve_sector(quote)
    math_findings, math_status = audit_math(resolved)
    if math_status == "inconclusive":
        raise ValueError(
            "Resolve incomplete, negative, or unverified figures before generating self-voice verdict audio."
        )
    if any(f.code in {"DISCOUNT_CONFLICT", "NEGATIVE_AMOUNT_REVIEW"} for f in math_findings):
        raise ValueError("Resolve conflicting amounts before generating self-voice verdict audio.")
    totals = audit_totals(resolved, math_findings, [])
    if totals.get("math_discrepancy_conflict"):
        raise ValueError("Resolve conflicting arithmetic checks before generating self-voice verdict audio.")
    rule_findings = audit_india_rules(resolved)

    if lang == "hi-IN":
        base = build_verdict_text(resolved, math_findings, math_status, rule_findings, lang="hi-IN")
        return f"{DISCLOSURE_HI} {base}", "hi-IN"
    base = build_verdict_text(resolved, math_findings, math_status, rule_findings, lang="en-IN")
    return f"{DISCLOSURE_EN} {base}", "en-IN"


def validate_reference_audio(audio_b64: str, audio_mime: str) -> tuple[bytes, str]:
    """Decode and strictly validate mono 16-bit PCM WAV in memory (exact frame length, duration, full RMS)."""
    if audio_mime not in _ALLOWED_WAV_MIMES:
        raise ValueError("Only mono 16-bit PCM WAV reference recordings are accepted.")
    try:
        raw = base64.b64decode(audio_b64.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Reference audio is not valid base64.") from exc
    if not raw or len(raw) > MAX_DECODED_AUDIO_BYTES:
        raise ValueError(f"Reference WAV must be non-empty and at most {MAX_DECODED_AUDIO_BYTES // 1024} KiB.")
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("Reference WAV header is invalid.")

    try:
        with wave.open(io.BytesIO(raw), "rb") as wf:
            channels = wf.getnchannels()
            rate = wf.getframerate()
            width = wf.getsampwidth()
            declared_frames = wf.getnframes()
            if wf.getcomptype() != "NONE":
                raise ValueError("Reference WAV must be uncompressed PCM.")
            if channels != 1 or width != 2 or not (8000 <= rate <= 48000):
                raise ValueError("Reference WAV must be mono 16-bit PCM at 8–48 kHz.")
            pcm = wf.readframes(declared_frames)
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValueError("Could not decode WAV reference clip.") from exc

    expected_pcm_bytes = declared_frames * 2
    if len(pcm) != expected_pcm_bytes or len(pcm) == 0:
        raise ValueError("Reference WAV PCM length does not match header frame count.")

    actual_dur = (len(pcm) // 2) / float(rate)
    if actual_dur < MIN_WAV_SECONDS or actual_dur > MAX_WAV_SECONDS:
        raise ValueError(f"Reference WAV must be {int(MIN_WAV_SECONDS)}–{int(MAX_WAV_SECONDS)} seconds long.")

    sample_count = len(pcm) // 2
    samples = struct.unpack(f"<{sample_count}h", pcm)
    rms = math.sqrt(sum(s * s for s in samples) / max(1, sample_count))
    if rms < 40.0:
        raise ValueError("Reference WAV appears silent. Record a clear 4–12 second sample.")

    # Keep consent bound to the original take, but never forward ancillary WAV metadata.
    clean = io.BytesIO()
    with wave.open(clean, "wb") as output:
        output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(pcm)
    return clean.getvalue(), hashlib.sha256(raw).hexdigest()


def _validate_returned_mp3(audio_b64: str) -> str:
    cleaned = audio_b64.strip()
    if len(cleaned) > 8 * 1024 * 1024:
        raise ValueError("Provider audio exceeds the verdict size limit.")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Provider returned invalid base64 audio.") from exc
    if len(raw) < MIN_RETURNED_MP3_BYTES:
        raise ValueError("Provider returned empty or truncated MP3.")
    # A tag alone is not audio. Require two adjacent complete MPEG Layer III
    # frames before returning the clip. The browser also decodes before sharing.
    pos = 0
    if raw.startswith(b"ID3"):
        for byte in raw[6:10]:
            if byte > 127:
                raise ValueError("Invalid ID3 tag length.")
            pos = (pos << 7) | byte
        pos += 10
    for _ in range(2):
        header = raw[pos:pos + 4]
        if len(header) != 4 or header[0] != 255 or header[1] & 0xE6 != 0xE2:
            raise ValueError("Missing MP3 frame.")
        version = (header[1] >> 3) & 3
        bitrate = header[2] >> 4
        frequency = (header[2] >> 2) & 3
        if version == 1 or bitrate in (0, 15) or frequency == 3:
            raise ValueError("Invalid MP3 frame.")
        rates = ((0,32,40,48,56,64,80,96,112,128,160,192,224,256,320) if version == 3 else
                 (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160))
        hz = (44100, 48000, 32000)[frequency] // {3: 1, 2: 2, 0: 4}[version]
        pos += (144000 if version == 3 else 72000) * rates[bitrate] // hz + ((header[2] >> 1) & 1)
        if pos > len(raw):
            raise ValueError("Truncated MP3 frame.")
    return cleaned


def preview_family_voice_script(quote: Quote, lang: SupportedLangCode) -> FamilyVoicePreviewResponse:
    """Return exact disclosed verdict script, SHA-256, and expiring single-use challenge (₹0 spend)."""
    settings = get_settings()
    live = content_studio_live_available(settings) and lang in {"en-IN", "hi-IN"}
    script, actual_lang = _build_verified_disclosed_script(quote, lang)
    script_sha = hashlib.sha256(script.encode("utf-8")).hexdigest()
    challenge_id = _issue_challenge(actual_lang, script_sha) if live else None
    return FamilyVoicePreviewResponse(
        script=script,
        script_sha256=script_sha,
        challenge_id=challenge_id,
        lang=actual_lang,  # type: ignore[arg-type]
        requested_lang=lang,
        live_enabled=live,
        privacy_notice=PRIVACY_NOTICE,
        telemetry=[
            make_event(
                "Content Studio",
                "voice-cloning-preview",
                0,
                source="fixture",
                note="preview script only; zero audio sent or generated",
            )
        ],
    )


def synthesize_family_voice(req: FamilyVoiceRequest) -> FamilyVoiceResponse:
    """Synthesize verified EN/HI verdict using zero-shot self-voice cloning (controlled local pilot only)."""
    settings = get_settings()
    if not content_studio_live_available(settings):
        raise HTTPException(
            503,
            "Self-voice verdict synthesis is disabled on this server (controlled local pilot only).",
        )
    if req.consent_own_voice is not True:
        raise HTTPException(422, "Explicit affirmative self-voice consent is required for every take.")
    if req.lang not in {"en-IN", "hi-IN"}:
        raise HTTPException(422, "Self-voice synthesis currently supports exact English or Hindi previews only.")

    audio_bytes, audio_sha = validate_reference_audio(req.audio_base64, req.audio_mime)
    final_script, actual_lang = _build_verified_disclosed_script(req.quote, req.lang)
    if actual_lang != req.lang:
        raise HTTPException(422, "Verified script language does not match requested language.")
    if len(final_script) > 1500:
        raise HTTPException(422, "Verdict script exceeds voice synthesis length limit.")

    script_sha = hashlib.sha256(final_script.encode("utf-8")).hexdigest()
    expected_binding = consent_binding_hash(req.lang, script_sha, audio_sha)
    if req.consent_statement_sha256.strip().lower() != expected_binding:
        raise HTTPException(
            422,
            "Consent must be re-confirmed for this exact recording, verdict script, and language.",
        )
    _redeem_atomically(expected_binding, req.challenge_id, req.lang, script_sha)

    events: list[TelemetryEvent] = []
    t0 = time.perf_counter()
    try:
        client = get_client()
        # Zero-shot ref_audio ONLY: omit deprecated ref_text & voice_id, never persist a voice profile.
        resp = client.voice_cloning.convert(
            text=final_script,
            ref_audio=("self_sample.wav", audio_bytes, "audio/wav"),
            language_code=actual_lang,  # type: ignore[arg-type]
            output_audio_codec="mp3",
            enable_cached_responses=False,
            request_options=request_options(operation="voice_clone", mode="bulbul:v4-clone"),
        )
        ms = int((time.perf_counter() - t0) * 1000)
        audio_out = getattr(resp, "audio", None) or getattr(resp, "audio_base64", None)
        if not audio_out and hasattr(resp, "audios") and getattr(resp, "audios"):
            audio_out = resp.audios[0]
        if not isinstance(audio_out, str) or not audio_out.strip():
            raise ValueError("Provider returned empty audio")
        valid_mp3_b64 = _validate_returned_mp3(audio_out)
        events.append(
            make_event(
                "Content Studio",
                "voice-cloning",
                ms,
                source="live",
                chars=len(final_script),
                note=f"zero-shot self-voice ({actual_lang})",
            )
        )
        return FamilyVoiceResponse(
            script=final_script,
            lang=actual_lang,  # type: ignore[arg-type]
            audio_base64=valid_mp3_b64,
            audio_mime="audio/mpeg",
            source="live",
            privacy_notice=PRIVACY_NOTICE,
            telemetry=events,
        )
    except HTTPException:
        raise
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Self-voice synthesis timed out. Standard verdict audio remains available.") from None
    except Exception:
        raise HTTPException(502, "Self-voice synthesis failed. Standard verdict audio remains available.") from None
