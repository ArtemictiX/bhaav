import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import ratelimit
from app.main import app
from app.sarvam import questions
from app.schemas import Quote, RowFlag


def estimate():
    return dict(vendor_type="garage", total_stated="2000.01", line_items=[
        dict(id="a", description="Engine oil", amount="1700"),
        dict(id="b", description="Polish", amount="300.01"),
    ])


def test_preview_keeps_target_out_of_message_and_preserves_estimate():
    quote = estimate()
    client = TestClient(app)
    for target, gap, left in [("1699.99", "0.01", "0.00"), ("1,800", "0.00", "100.00")]:
        r = client.post("/api/budget-preview", json=dict(quote=quote, target=target, reconsider=["b"]))
        assert r.status_code == 200
        result = r.json()
        assert result["baseline"] == "2000.01" and result["projected"] == "1700.00"
        assert result["shortfall"] == gap and result["headroom"] == left
        assert target.replace(",", "") not in result["message"]
        assert "₹300.01" in result["message"]
    assert client.post("/api/budget-preview", json=dict(quote=quote, target=2000)).json()["projected"] == "2000.01"


@pytest.mark.parametrize("selection", [["b","b"], ["c"], ["a","b"]])
def test_invalid_scenarios(selection):
    payload = dict(quote=estimate(), target=1500, reconsider=selection)
    assert TestClient(app).post("/api/budget-preview", json=payload).status_code == 422


@pytest.mark.parametrize("change", [dict(total_stated=2100), dict(vendor_type="hospital"),
                                    dict(vendor_type="lab"), dict(vendor_type="pharmacy")])
def test_no_conflicting_or_clinical_cuts(change):
    payload = dict(quote=estimate() | change, target=1500, reconsider=["b"])
    assert TestClient(app).post("/api/budget-preview", json=payload).status_code == 422


def test_ledger_atomic_and_persistent(tmp_path):
    path = tmp_path / "daily.db"
    def attempt(_):
        try:
            ratelimit._reserve_on_disk(path, 3)
            return 200
        except HTTPException as exc:
            return exc.status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(attempt, range(8))) == [200]*3 + [429]*5
    ratelimit.reset_rate_limits()
    assert attempt(None) == 429
    with pytest.raises(HTTPException) as exc:
        ratelimit._reserve_on_disk(tmp_path / "missing" / "daily.db", 2)
    assert exc.value.status_code == 503


def test_only_provider_submissions_consume_ledger(tmp_path, monkeypatch):
    ledger = tmp_path / "daily.db"
    settings = SimpleNamespace(max_daily_provider_calls=1, provider_call_ledger=ledger)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: settings)
    ratelimit.reset_rate_limits()
    with ratelimit._http_budget_context():
        ratelimit.provider_timeout(10, submission=False)
        assert not ledger.exists()
        ratelimit.provider_timeout(10, operation="extract", mode="basic", pages=1)
        ratelimit.reset_rate_limits()
        with pytest.raises(HTTPException) as exc:
            ratelimit.provider_timeout(10, operation="extract", mode="basic", pages=1)
        assert exc.value.status_code == 429
    ratelimit.reset_rate_limits()


def test_wrong_row_or_cross_language_amount_falls_back(monkeypatch):
    quote = Quote.model_validate(estimate())
    flag = RowFlag(row_id="b", label="vague_lump_sum", severity="amber", message="Check")
    sdk = Mock()
    live_cfg = SimpleNamespace(
        bhaav_mode="live", key_configured=True, llm_model="sarvam-105b",
        max_daily_provider_calls=10, max_daily_spend_paise=10_000, provider_call_ledger=None,
    )
    monkeypatch.setattr(questions, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(questions, "get_client", lambda: sdk)
    for en, local, expected in [("1700","1700",False), ("300.01","1700",False), ("300.01","300.01",True)]:
        text = json.dumps(dict(questions=[dict(row_id="b", text_en=f"Polish ₹{en}?", text_local=f"पॉलिश ₹{local}?")]))
        sdk.chat.completions_v2.return_value.choices = [SimpleNamespace(message=SimpleNamespace(content=text))]
        with ratelimit._http_budget_context():
            result = questions.generate_questions(quote, [], [flag], [])
        assert bool(result and result[0].source == "sarvam-105b") == expected


def test_budget_preview_blocks_removing_only_priced_row_with_zero_row_and_tax():
    quote = dict(
        vendor_type="garage",
        subtotal_stated="1000",
        tax_lines=[dict(label="GST", rate_percent="18", amount="180")],
        total_stated="1180",
        line_items=[
            dict(id="a", description="Oil change", amount="1000"),
            dict(id="b", description="Complimentary wash", amount="0"),
        ],
    )
    resp = TestClient(app).post("/api/budget-preview", json=dict(quote=quote, target="500", reconsider=["a"]))
    assert resp.status_code == 422


def test_budget_preview_blocks_auto_detected_clinical_sector():
    quote = dict(
        vendor_type="other",
        total_stated="2500",
        line_items=[
            dict(id="a", description="CBC blood test", amount="1500"),
            dict(id="b", description="Diagnostic lab panel", amount="1000"),
        ],
    )
    resp = TestClient(app).post("/api/budget-preview", json=dict(quote=quote, target="1500", reconsider=["b"]))
    assert resp.status_code == 422
    # Checking total without removing clinical charges remains allowed
    ok = TestClient(app).post("/api/budget-preview", json=dict(quote=quote, target="2000", reconsider=[]))
    assert ok.status_code == 200
    assert ok.json()["shortfall"] == "500.00"


def test_ledger_rejects_paths_inside_repository():
    from app.config import BACKEND_DIR

    inside = BACKEND_DIR / ".cache" / "should_not_create.db"
    with pytest.raises(HTTPException) as exc:
        ratelimit._reserve_on_disk(inside, 5)
    assert exc.value.status_code == 503
    assert not inside.exists()


def test_questions_reraises_non_429_http_exception(monkeypatch):
    quote = Quote.model_validate(estimate())
    flag = RowFlag(row_id="b", label="vague_lump_sum", severity="amber", message="Check")
    sdk = Mock()
    sdk.chat.completions_v2.side_effect = HTTPException(status_code=503, detail="ledger unavailable")
    live_cfg = SimpleNamespace(
        bhaav_mode="live", key_configured=True, llm_model="sarvam-105b",
        max_daily_provider_calls=10, max_daily_spend_paise=10_000, provider_call_ledger=None,
    )
    monkeypatch.setattr(questions, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(ratelimit, "get_settings", lambda: live_cfg)
    monkeypatch.setattr(questions, "get_client", lambda: sdk)
    with pytest.raises(HTTPException) as exc:
        with ratelimit._http_budget_context():
            questions.generate_questions(quote, [], [flag], [])
    assert exc.value.status_code == 503
