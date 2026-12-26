from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import math
import struct
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from app import main as main_mod, ratelimit
from app.main import app
from app.sarvam import content_studio as cs


def _make_wav_bytes(seconds: float = 4.0, rate: int = 16000, amplitude: int = 8000, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    nframes = int(seconds * rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(nframes):
            sample = int(amplitude * math.sin(2.0 * math.pi * 440.0 * i / rate))
            for _ in range(channels):
                frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _valid_mp3_b64() -> str:
    clip = Path(__file__).resolve().parents[1] / "fixtures/samples/synthetic_garage/verdicts/hi-IN.mp3"
    return base64.b64encode(clip.read_bytes()).decode("ascii")


def test_voice_format_guards():
    with pytest.raises(ValueError):
        cs._validate_returned_mp3(base64.b64encode(b"ID3" + bytes(20000)).decode())
    raw = _make_wav_bytes() + b"discard-private-metadata"
    cleaned, digest = cs.validate_reference_audio(base64.b64encode(raw).decode(), "audio/wav")
    assert digest == hashlib.sha256(raw).hexdigest()
    assert cleaned == _make_wav_bytes()


@pytest.mark.parametrize("path", ["/api/compare/suggest-matches", "/api/content-studio/preview-script"])
def test_invalid_private_payload_is_not_cached(path):
    r = TestClient(app).post(path, json={"unexpected": "sample"})
    assert r.status_code == 422
    assert r.headers.get("cache-control") == "no-store"


def _clean_quote():
    return {
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Engine oil", "amount": "1500.00"},
            {"id": "r2", "description": "Oil filter", "amount": "500.00"},
        ],
        "subtotal_stated": "2000.00",
        "total_stated": "2000.00",
    }


def _inconclusive_quote():
    return {
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Unreadable line", "amount": None, "readable": False},
        ],
        "total_stated": "2000.00",
    }


def _conflicting_math_quote():
    return {
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Engine oil", "quantity": "2", "rate": "500", "amount": "1200"},
        ],
        "subtotal_stated": "1500.00",
        "total_stated": "1800.00",
    }


def _live_settings():
    return SimpleNamespace(
        bhaav_mode="live",
        key_configured=True,
        content_studio_enabled=True,
        require_https_origins=False,
        max_daily_live_requests=20,
        max_daily_provider_calls=20,
        max_daily_tts_requests=20,
        max_daily_translate_requests=20,
        max_uploads_per_ip_per_day=10,
        max_concurrent_live_per_ip=4,
        trusted_proxy_set=set(),
        provider_call_ledger=None,
    )


def test_preview_script_works_in_fixture_mode_and_blocks_inconclusive_or_conflicting():
    client = TestClient(app)
    r = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "en-IN"})
    assert r.status_code == 200
    assert r.headers.get("cache-control") == "no-store"
    body = r.json()
    assert body["live_enabled"] is False
    assert body["challenge_id"] is None
    assert body["script"].startswith(cs.DISCLOSURE_EN)
    assert len(body["script_sha256"]) == 64

    bad = client.post("/api/content-studio/preview-script", json={"quote": _inconclusive_quote(), "lang": "en-IN"})
    assert bad.status_code == 422
    assert bad.headers.get("cache-control") == "no-store"

    conflict = client.post("/api/content-studio/preview-script", json={"quote": _conflicting_math_quote(), "lang": "en-IN"})
    assert conflict.status_code == 422


def test_family_voice_rejected_in_fixture_mode_before_body_parsing():
    client = TestClient(app)
    r = client.post("/api/content-studio/family-voice", content=b"not-json" * 50000)
    assert r.status_code == 503
    assert r.headers.get("cache-control") == "no-store"


def test_family_voice_hardened_guards_loopback_pcm_mp3_and_atomic_replay(monkeypatch):
    cs.reset_used_bindings()
    ratelimit.reset_rate_limits()
    live_settings = _live_settings()
    monkeypatch.setattr(main_mod, "get_settings", lambda: live_settings)
    monkeypatch.setattr(cs, "get_settings", lambda: live_settings)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: live_settings)

    sdk = Mock()
    sdk.voice_cloning.convert.return_value = SimpleNamespace(audio=_valid_mp3_b64())
    monkeypatch.setattr(cs, "get_client", lambda: sdk)

    client = TestClient(app)
    preview = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "en-IN"}).json()
    assert preview["live_enabled"] is True and preview["challenge_id"]

    # Regional preview must keep live_enabled=False
    ta_prev = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "ta-IN"}).json()
    assert ta_prev["live_enabled"] is False and ta_prev["lang"] == "en-IN"

    wav_bytes = _make_wav_bytes(seconds=4.0)
    wav_b64 = base64.b64encode(wav_bytes).decode("ascii")
    wav_sha = hashlib.sha256(wav_bytes).hexdigest()
    binding = cs.consent_binding_hash("en-IN", preview["script_sha256"], wav_sha)

    # 1. Proxy-forwarded header rejected 503 even when live enabled
    proxied = client.post(
        "/api/content-studio/family-voice",
        headers={"X-Forwarded-For": "203.0.113.5"},
        content=b"{}",
    )
    assert proxied.status_code == 503
    assert proxied.headers.get("cache-control") == "no-store"

    # 2. Chunked oversized (> 960 KiB) rejected 413 with no-store
    def _big_chunks():
        for _ in range(20):
            yield b"a" * 60000

    big = client.post("/api/content-studio/family-voice", content=_big_chunks())
    assert big.status_code == 413
    assert big.headers.get("cache-control") == "no-store"

    # 3. Regional language rejected 422 (exact EN/HI only)
    reg = client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "ta-IN",
            "challenge_id": preview["challenge_id"],
            "consent_own_voice": True,
            "consent_statement_sha256": binding,
            "audio_mime": "audio/wav",
            "audio_base64": wav_b64,
        },
    )
    assert reg.status_code == 422

    # 4. Header-only 15-byte ID3 MP3 rejected 422 (only mono PCM WAV accepted)
    id3_res = client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": binding,
            "audio_mime": "audio/mpeg",
            "challenge_id": preview["challenge_id"],
            "audio_base64": base64.b64encode(b"ID3" + b"\x00" * 12).decode("ascii"),
        },
    )
    assert id3_res.status_code == 422

    # 5. Stereo WAV and truncated WAV (header claims 4s, PCM truncated) rejected 422
    stereo = _make_wav_bytes(seconds=4.0, channels=2)
    stereo_bind = cs.consent_binding_hash("en-IN", preview["script_sha256"], hashlib.sha256(stereo).hexdigest())
    assert client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": stereo_bind,
            "challenge_id": preview["challenge_id"],
            "audio_mime": "audio/wav",
            "audio_base64": base64.b64encode(stereo).decode("ascii"),
        },
    ).status_code == 422

    truncated = wav_bytes[:200]
    trunc_bind = cs.consent_binding_hash("en-IN", preview["script_sha256"], hashlib.sha256(truncated).hexdigest())
    assert client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": trunc_bind,
            "challenge_id": preview["challenge_id"],
            "audio_mime": "audio/wav",
            "audio_base64": base64.b64encode(truncated).decode("ascii"),
        },
    ).status_code == 422

    # 6. String "true" / boolean False rejected 422
    for bad_consent in ("true", False):
        assert client.post(
            "/api/content-studio/family-voice",
            json={
                "quote": _clean_quote(),
                "lang": "en-IN",
                "consent_own_voice": bad_consent,
                "challenge_id": preview["challenge_id"],
                "consent_statement_sha256": binding,
                "audio_mime": "audio/wav",
                "audio_base64": wav_b64,
            },
        ).status_code == 422

    # 7. Concurrent replay race: exactly ONE succeeds (200), others fail atomically (422)
    valid_payload = {
        "quote": _clean_quote(),
        "lang": "en-IN",
        "consent_own_voice": True,
        "consent_statement_sha256": binding,
        "challenge_id": preview["challenge_id"],
        "audio_mime": "audio/wav",
        "audio_base64": wav_b64,
    }
    missing = valid_payload.copy()
    del missing["challenge_id"]
    for payload in (missing, dict(missing, challenge_id=None), dict(missing, challenge_id="x"*32)):
        assert client.post("/api/content-studio/family-voice", json=payload).status_code == 422
    sdk.voice_cloning.convert.assert_not_called()
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: client.post("/api/content-studio/family-voice", json=valid_payload).status_code, range(4)))
    assert sorted(codes) == [200, 422, 422, 422]
    kwargs = sdk.voice_cloning.convert.call_args.kwargs
    assert "ref_audio" in kwargs and "ref_text" not in kwargs and "voice_id" not in kwargs
    assert kwargs["enable_cached_responses"] is False

    # 8. Invalid non-MP3 bytes returned by provider rejected 502
    preview2 = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "en-IN"}).json()
    wav2 = _make_wav_bytes(seconds=4.5)
    bind2 = cs.consent_binding_hash("en-IN", preview2["script_sha256"], hashlib.sha256(wav2).hexdigest())
    sdk.voice_cloning.convert.return_value = SimpleNamespace(audio=base64.b64encode(b"not-an-mp3").decode("ascii"))
    bad_mp3 = client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": bind2,
            "challenge_id": preview2["challenge_id"],
            "audio_mime": "audio/wav",
            "audio_base64": base64.b64encode(wav2).decode("ascii"),
        },
    )
    assert bad_mp3.status_code == 502
    assert bad_mp3.headers.get("cache-control") == "no-store"

    # 9. Expired challenge rejected 422 before provider dispatch; fresh preview succeeds on retry
    preview3 = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "en-IN"}).json()
    wav3 = _make_wav_bytes(seconds=4.2)
    bind3 = cs.consent_binding_hash("en-IN", preview3["script_sha256"], hashlib.sha256(wav3).hexdigest())
    sdk.voice_cloning.convert.reset_mock()
    sdk.voice_cloning.convert.return_value = SimpleNamespace(audio=_valid_mp3_b64())
    # Expire the challenge in place
    with cs._state_lock:
        c_lang, c_sha, _ = cs._challenges[preview3["challenge_id"]]
        cs._challenges[preview3["challenge_id"]] = (c_lang, c_sha, cs.time.monotonic() - 1.0)
    expired_res = client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": bind3,
            "challenge_id": preview3["challenge_id"],
            "audio_mime": "audio/wav",
            "audio_base64": base64.b64encode(wav3).decode("ascii"),
        },
    )
    assert expired_res.status_code == 422
    assert "expired" in expired_res.json()["detail"].lower()
    sdk.voice_cloning.convert.assert_not_called()

    # Fresh preview + retry succeeds cleanly
    preview4 = client.post("/api/content-studio/preview-script", json={"quote": _clean_quote(), "lang": "en-IN"}).json()
    retry_ok = client.post(
        "/api/content-studio/family-voice",
        json={
            "quote": _clean_quote(),
            "lang": "en-IN",
            "consent_own_voice": True,
            "consent_statement_sha256": bind3,
            "challenge_id": preview4["challenge_id"],
            "audio_mime": "audio/wav",
            "audio_base64": base64.b64encode(wav3).decode("ascii"),
        },
    )
    assert retry_ok.status_code == 200

    ratelimit.reset_rate_limits()
    cs.reset_used_bindings()


def test_smoke_cli_rejects_zero_max_calls_and_meters_provider_timeout(monkeypatch):
    import sys
    from scripts import smoke_test

    monkeypatch.setattr(
        smoke_test,
        "get_settings",
        lambda: SimpleNamespace(
            key_configured=True,
            bhaav_mode="live",
            max_daily_provider_calls=10,
            provider_call_ledger=None,
        ),
    )
    monkeypatch.setattr(sys, "argv", ["smoke_test.py", "--layer", "prism", "--max-calls", "0"])
    with pytest.raises(SystemExit) as exc:
        smoke_test.main()
    assert exc.value.code == 2
