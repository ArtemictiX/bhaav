from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.sarvam import dictate as dictate_mod
from app.sarvam.dictate import parse_dictated_lines


def _estimate():
    return {
        "vendor_type": "garage",
        "total_stated": "15000.00",
        "line_items": [
            {"id": "a", "description": "Engine oil", "amount": "12000.00"},
            {"id": "b", "description": "Polish", "amount": "3000.00"},
        ],
    }


def test_budget_preview_reserve_protection_and_privacy():
    client = TestClient(app)
    # Budget 15,000, keep 2,000 aside -> spendable cap 13,000.
    # Projected without Polish (3,000) is 12,000 -> 1,000 headroom below spendable cap.
    r = client.post(
        "/api/budget-preview",
        json={"quote": _estimate(), "target": "15000", "reserve": "2000", "reconsider": ["b"]},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["reserve"] == "2000.00"
    assert body["spendable"] == "13000.00"
    assert body["projected"] == "12000.00"
    assert body["headroom"] == "1000.00"
    assert body["shortfall"] == "0.00"
    assert "15000" not in body["message"]
    assert "2000" not in body["message"]
    assert "13000" not in body["message"]

    # Reserve exceeding target floors spendable at 0.00 cleanly
    r2 = client.post(
        "/api/budget-preview",
        json={"quote": _estimate(), "target": "10000", "reserve": "12000", "reconsider": []},
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["spendable"] == "0.00"
    assert b2["shortfall"] == "15000.00"
    assert b2["headroom"] == "0.00"

    # Negative reserve rejected by schema
    r3 = client.post(
        "/api/budget-preview",
        json={"quote": _estimate(), "target": "15000", "reserve": "-500", "reconsider": []},
    )
    assert r3.status_code == 422


def test_parse_dictated_lines_preserves_indian_commas_indic_digits_and_review_flags():
    items = parse_dictated_lines("Clutch cable 1,200, engine oil ₹1,850 and misc consumables ६००; painting check")
    assert len(items) == 4
    assert items[0].description == "Clutch cable" and items[0].amount == Decimal("1200.00") and not items[0].needs_review
    assert items[1].description == "engine oil" and items[1].amount == Decimal("1850.00") and not items[1].needs_review
    assert items[2].description == "misc consumables" and items[2].amount == Decimal("600.00") and not items[2].needs_review
    assert items[3].description == "painting check" and items[3].amount is None and items[3].needs_review

    # Negative figure and missing description require review; PII redacted
    flagged = parse_dictated_lines("Refund -400, 9876543210 500")
    assert flagged[0].amount is None and flagged[0].needs_review
    assert "9876543210" not in flagged[1].description


def test_dictate_endpoint_fixture_and_validation_guards():
    client = TestClient(app)
    health = client.get("/api/health").json()
    assert health["dictate_available"] is True

    # Fixture default sample works with zero spend
    r = client.post("/api/dictate-items", data={"sample_text": "Brake pads 2,400 aur labour 800"})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "fixture"
    assert len(body["items"]) == 2
    assert body["items"][0]["description"] == "Brake pads" and body["items"][0]["amount"] == "2400.00"
    assert body["items"][1]["description"] == "labour" and body["items"][1]["amount"] == "800.00"

    # Oversized text rejected
    r_long = client.post("/api/dictate-items", data={"sample_text": "a" * 650})
    assert r_long.status_code == 400

    # Unsupported audio MIME rejected
    r_mime = client.post("/api/dictate-items", files={"file": ("clip.txt", b"abc", "text/plain")})
    assert r_mime.status_code == 415


def test_dictate_live_mocked_sdk_and_http_exception_handling(monkeypatch):
    sdk = Mock()
    sdk.dictate.transcribe.return_value = SimpleNamespace(
        transcript="umm clutch cable one thousand two hundred rupees",
        text="Clutch cable 1,200, labour 500",
        language_code="hi-IN",
        model="dictate",
        degraded=None,
    )
    from app import ratelimit

    live_cfg = SimpleNamespace(
        bhaav_mode="live", key_configured=True,
        max_daily_provider_calls=10, max_daily_spend_paise=10_000, provider_call_ledger=None,
    )
    monkeypatch.setattr(dictate_mod, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(dictate_mod, "get_client", lambda: sdk)

    with ratelimit._http_budget_context():
        res = dictate_mod.dictate_line_items(b"fake-audio", "clip.webm", "audio/webm", lang="hi-IN")
    assert res.source == "live"
    # Dictate expects a JSON array of word entries. A terms wrapper returns HTTP 400.
    vocabulary = sdk.dictate.transcribe.call_args.kwargs["vocabulary"]
    assert isinstance(vocabulary, list) and {"word": "GSTIN"} in vocabulary
    assert all(1 <= len(entry["word"]) <= 64 for entry in vocabulary)
    assert res.cleaned_text == "Clutch cable 1,200, labour 500"
    assert len(res.items) == 2
    assert res.items[0].amount == Decimal("1200.00")
    assert res.telemetry[0].product == "Sarvam Dictate"

    # 429 abstains cleanly; 503 re-raises
    sdk.dictate.transcribe.side_effect = HTTPException(status_code=429, detail="budget")
    with ratelimit._http_budget_context():
        res_429 = dictate_mod.dictate_line_items(b"fake-audio", "clip.webm", "audio/webm")
    assert res_429.source == "abstain" and res_429.items == []

    sdk.dictate.transcribe.side_effect = HTTPException(status_code=503, detail="ledger down")
    with pytest.raises(HTTPException) as exc:
        with ratelimit._http_budget_context():
            dictate_mod.dictate_line_items(b"fake-audio", "clip.webm", "audio/webm")
    assert exc.value.status_code == 503
