"""Hosted paths must work without submitting a single provider request."""
import pytest
from fastapi.testclient import TestClient

from app import main, ratelimit
from app.config import Settings, get_settings


@pytest.fixture
def hosted(monkeypatch):
    settings = get_settings()
    for name, value in {
        "bhaav_mode": "live", "require_https_origins": True,
        "sarvam_api_key": "offline-test", "max_daily_provider_calls": 0,
        "max_daily_spend_paise": 0,
    }.items():
        monkeypatch.setattr(settings, name, value)
    for name in ("run_preflight", "run_extract", "audit_quote_with_prism",
                 "generate_questions", "speak_verdict"):
        monkeypatch.setattr(main, name, lambda *a, **kw: pytest.fail("Paid path reached"))
    return TestClient(main.app)


def test_all_public_samples_remain_available_after_budget_exhaustion(hosted):
    assert hosted.get("/api/health").json()["bundled_samples"] is True
    samples = hosted.get("/api/samples").json()
    assert len(samples) == 6
    for sample in samples:
        fields = {"sample_id": sample["id"]}
        response = hosted.post("/api/analyze", data=fields)
        assert response.status_code == 200
        result = response.json()
        assert result["preflight"]["source"] == "fixture"
        assert all(e["source"] != "live" for e in result["telemetry"])
        quote = result["quote"]
        if sample["id"] == "synthetic_garage":
            assert "400" in result["audit"]["verdict_en"]
            for language in main.SUPPORTED_LANGUAGES:
                audio = hosted.post("/api/verdict/speak", json={"quote": quote, "lang": language["code"]})
                assert audio.json()["source"] == "recorded_sample"
        quote["line_items"][0]["description"] = "Edited service"
        fallback = hosted.post("/api/verdict/speak?sample_only=true", json={"quote": quote, "lang": "ta-IN"})
        assert fallback.status_code == 200
        assert fallback.json()["source"] == "abstain" and not fallback.json().get("audio_base64")
        edited = hosted.post("/api/audit", params=fields, json=quote)
        assert edited.status_code == 200
        assert all(e["source"] != "live" for e in edited.json()["telemetry"])
    assert not ratelimit._global_live_count


def test_render_live_cannot_fall_back_to_ephemeral_storage(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    for https in (False, True):
        with pytest.raises(ValueError, match="external spending ledger"):
            Settings(_env_file=None, bhaav_mode="live", require_https_origins=https,
                     cors_origins="https://example.org", spend_store_url=None)
    assert Settings(_env_file=None, bhaav_mode="fixture").bhaav_mode == "fixture"


def test_initial_manual_entry_stays_free_without_bypassing_limits_on_edits(hosted):
    quote = {"vendor_type": "other", "document_type": "estimate",
             "line_items": [{"id": "r1", "description": "", "quantity": "1", "amount": None}]}
    assert hosted.post("/api/audit", json=quote).status_code == 200
    assert not ratelimit._global_live_count
    quote["line_items"][0].update(description="Materials", amount="100")
    assert hosted.post("/api/audit", json=quote).status_code == 503


def test_practice_text_does_not_submit_voice_or_draw_budget(hosted):
    payload = {"row_id": "r1", "row_description": "Materials", "generate_audio": False}
    result = hosted.post("/api/rehearse/start", json=payload)
    assert result.status_code == 200 and result.json()["vendor_reply"]
    assert not result.json().get("audio_base64")
    assert not ratelimit._global_live_count
    assert hosted.post("/api/rehearse/start", json={**payload, "generate_audio": True}).status_code == 503


@pytest.mark.parametrize("path", ["extract", "analyze", "preflight"])
def test_public_upload_needs_explicit_confirmation_before_provider_work(hosted, path):
    data = (get_settings().samples_dir / "synthetic_garage/image.png").read_bytes()
    for fields in ({}, {"confirmation": "yes"}, {"force": "true"}):
        denied = hosted.post("/api/" + path, data=fields, files={"file": ("a.png", data, "image/png")})
        assert denied.status_code == 422 and "redaction" in denied.json()["detail"]
    response = hosted.post("/api/" + path, data={"confirmation": "redacted-v1"},
                           files={"file": ("a.png", data, "image/png")})
    assert response.status_code == 503  # confirmation cannot override a disabled budget
    assert not ratelimit._global_live_count
