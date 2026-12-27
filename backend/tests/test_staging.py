import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app import ratelimit
from app.config import Settings, get_settings
from app.main import app
from app.sarvam import client, extract, rehearse


@pytest.fixture
def live(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "offline-test")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    monkeypatch.setattr(client, "_cached_client", lambda *_: pytest.fail("Unexpected provider access"))
    return settings


def test_render_fixture_boot():
    path = Path(__file__).resolve().parents[2] / "render.yaml"
    service, = yaml.safe_load(path.read_text())["services"]
    env = {e["key"]: e.get("value") for e in service["envVars"]}
    assert service["rootDir"] == "backend" and service["autoDeployTrigger"] == "off"
    assert service["numInstances"] == 1 and "--workers 1" in service["startCommand"]
    assert env["BHAAV_MODE"] == "fixture" and "SARVAM_API_KEY" not in env
    assert env["MAX_DAILY_PROVIDER_CALLS"] == "0" and env["REQUIRE_HTTPS_ORIGINS"] == "true"
    api = TestClient(app)
    assert api.get(service["healthCheckPath"]).json() == {"status": "ready", "mode": "fixture"}


def test_readiness_rejects_missing_samples(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "samples_dir", property(lambda _: tmp_path))
    assert TestClient(app).get("/api/ready").status_code == 503


def test_live_readiness_and_zero_cap(live, monkeypatch):
    api = TestClient(app)
    assert api.get("/api/ready").status_code == 200
    monkeypatch.setattr(live, "max_daily_provider_calls", 0)
    assert api.get("/api/ready").status_code == 503
    assert api.post("/api/audit", json={}).status_code == 429
    monkeypatch.setattr(live, "max_daily_provider_calls", 10)
    monkeypatch.setattr(live, "sarvam_api_key", None)
    assert api.get("/api/ready").status_code == 503


def test_deployed_origins():
    def hosted(origins):
        return Settings(_env_file=None, require_https_origins=True, cors_origins=origins)

    origin = "https://example.vercel.app"
    assert hosted(origin + "/").cors_origins_list == [origin]
    for invalid in ("", "*", "https://*.vercel.app", "http://example.org", "https://localhost",
                    "https://a@example.org", origin + "/api", origin + "?q=x", origin + ",*"):
        with pytest.raises(ValidationError):
            hosted(invalid)


@pytest.mark.parametrize(("path", "payload", "blocked"), [
    ("analyze", {"data": {"sample_id": "synthetic_garage"}}, "llm"),
    ("verdict/speak", {"json": {"quote": {}, "lang": "bn-IN"}}, "translate"),
    ("rehearse/turn", {"json": {"row_id": "r1", "row_description": "Oil", "user_text": "Why?"}}, "tts"),
])
def test_combined_limits_are_atomic(live, monkeypatch, path, payload, blocked):
    monkeypatch.setattr(live, f"max_daily_{blocked}_requests", 0)
    response = TestClient(app).post("/api/" + path, **payload)
    assert response.status_code == 429 and blocked in response.json()["detail"]
    assert not ratelimit._op_counts and not ratelimit._global_live_count


def test_invalid_upload_does_not_spend_quota(live):
    response = TestClient(app).post("/api/extract", files={"file": ("empty.png", b"", "image/png")})
    assert response.status_code == 400
    assert not ratelimit._global_live_count


@pytest.mark.parametrize("audio", [True, False])
def test_provider_timeout_is_actionable_without_retry(live, monkeypatch, audio):
    calls = []

    def timeout(**kwargs):
        calls.append(kwargs["request_options"])
        raise TimeoutError("internal context")

    if audio:
        monkeypatch.setattr(rehearse, "get_client", lambda: SimpleNamespace(
            speech_to_text=SimpleNamespace(transcribe=timeout)))
        path, file = "/api/rehearse/transcribe", ("test.webm", b"clip", "audio/webm")
    else:
        monkeypatch.setattr(extract, "get_client", lambda: SimpleNamespace(doc_ai=SimpleNamespace(extract=timeout)))
        path, file = "/api/extract", ("test.png", Path(__file__).parents[1].joinpath("fixtures/samples/synthetic_garage/image.png").read_bytes(), "image/png")
    response = TestClient(app).post(path, files={"file": file})
    assert response.status_code == 504 and "timed out" in response.json()["detail"]
    assert "internal context" not in response.text
    assert calls == [{"max_retries": 0, "timeout_in_seconds": 20}]


def test_deadline_and_provider_budget_across_threadpool(live, monkeypatch):
    monkeypatch.setattr(live, "max_daily_provider_calls", 2)
    now = 100.0
    monkeypatch.setattr(ratelimit, "monotonic", lambda: now)
    request = Request({"type": "http", "path": "/api/audit", "headers": []})

    async def exercise():
        nonlocal now
        with ratelimit.live_concurrency_guard(request):
            assert await run_in_threadpool(
                lambda: client.request_options(operation="prism", mode="sarvam-prism")
            ) == {"max_retries": 0, "timeout_in_seconds": 20}
            now += 25
            assert client.request_options(submission=False)["timeout_in_seconds"] == 3
            assert client.request_options(operation="prism", mode="sarvam-prism")["timeout_in_seconds"] == 3
            with pytest.raises(HTTPException) as raised:
                await run_in_threadpool(lambda: client.request_options(operation="prism", mode="sarvam-prism"))
            assert raised.value.status_code == 429
            now += 3
            with pytest.raises(TimeoutError):
                client.request_options(submission=False)
        assert ratelimit.provider_timeout(20, submission=False) == 20
        with pytest.raises(HTTPException) as standalone:
            ratelimit.provider_timeout(20, submission=True, operation="prism", mode="sarvam-prism")
        assert standalone.value.status_code == 429

    asyncio.run(exercise())


def test_proxy_chain_only_trusts_configured_hops():
    request = Request({"type": "http", "client": ("192.0.2.1", 80),
                       "headers": [(b"x-forwarded-for", b"192.0.2.3, 192.0.2.2")]})
    assert ratelimit._client_ip(request, set()) == "192.0.2.1"
    assert ratelimit._client_ip(request, {"192.0.2.1"}) == "192.0.2.2"
    assert ratelimit._client_ip(request, {"192.0.2.1", "192.0.2.2"}) == "192.0.2.3"


def test_provider_budget_429_stops_fallback_chains(live, monkeypatch):
    from app.sarvam import decisions, preflight

    monkeypatch.setattr(live, "max_daily_provider_calls", 0)
    never_call = SimpleNamespace(
        decisions=SimpleNamespace(create=lambda **kw: pytest.fail("SDK create must not run on 429")),
        text_to_speech=SimpleNamespace(convert=lambda **kw: pytest.fail("TTS convert must not run on 429")),
    )
    monkeypatch.setattr(preflight, "get_client", lambda: never_call)
    monkeypatch.setattr(decisions, "get_client", lambda: never_call)
    monkeypatch.setattr(rehearse, "get_client", lambda: never_call)
    req = Request({"type": "http", "path": "/api/analyze", "headers": []})

    with ratelimit.live_concurrency_guard(req):
        # Preflight fails fast with 429 before running Document AI Extract
        with pytest.raises(HTTPException) as exc:
            preflight.run_preflight(b"png", "image/png")
        assert exc.value.status_code == 429

        # Decisions abstains cleanly on 429 without invoking _fallback_105b
        monkeypatch.setattr(decisions, "_fallback_105b", lambda *a, **kw: pytest.fail("fallback_105b must not run on 429"))
        dec_events = []
        ans = decisions.decide("sarvam-prism", "{}", {"q1": {"type": "noul", "instructions": "test"}}, events=dec_events)
        assert ans["q1"]["source"] == "abstain"
        assert any("budget reached" in (e.note or "") for e in dec_events)

        # Bulbul v4 Flash abstains cleanly on 429 without attempting bulbul:v3 fallback
        tts_events = []
        audio, mime = rehearse._synthesize_tts("₹400 अंतर है।", "hi-IN", "garage", tts_events)
        assert (audio, mime) == (None, None)
        assert len(tts_events) == 1 and "skipped v3 fallback" in (tts_events[0].note or "")


def test_last_provider_slot_exhausted_between_prism_and_fallback(live, monkeypatch):
    from app.sarvam import decisions

    monkeypatch.setattr(live, "max_daily_provider_calls", 1)
    calls = []

    def failed_prism(**kwargs):
        calls.append(kwargs["model"])
        raise ValueError("unavailable")

    provider = SimpleNamespace(
        decisions=SimpleNamespace(create=failed_prism),
        chat=SimpleNamespace(completions_v2=lambda **kw: pytest.fail("fallback exceeded cap")),
    )
    monkeypatch.setattr(decisions, "get_client", lambda: provider)
    events = []
    with ratelimit.live_concurrency_guard(Request({"type": "http", "path": "/api/audit", "headers": []})):
        answers = decisions.decide(live.prism_model, "{}", {"q": {"type": "noul"}}, events=events)
    assert calls == [live.prism_model]
    assert answers["q"]["source"] == "abstain"
    assert events[-1].model == live.llm_model and "budget reached" in events[-1].note

