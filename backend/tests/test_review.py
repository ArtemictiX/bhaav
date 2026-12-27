from decimal import Decimal
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.cache import demo_cache_key
from app.config import get_settings
from app.sarvam import extract
from app.sarvam.decisions import map_decisions_to_flags
from app.telemetry import make_event
from app.diff_engine import compare_quotes
from app.main import app
from app.math_engine import audit_math
from app.sarvam.extract import normalize_extracted_payload
from app.schemas import LineItem, Quote, TaxLine


def bill(amount=1000, **kwargs):
    return Quote(line_items=[LineItem(id="r1", description="तेल", amount=amount, **kwargs)])


def test_incomplete_and_rounding():
    for q in (Quote(), bill(), bill(None, rate=1000)):
        assert audit_math(q)[1] == "inconclusive"
    q = bill(None, rate=1000)
    q.subtotal_stated = Decimal("1000")
    assert audit_math(q)[0][0].code == "SUBTOTAL_INCONCLUSIVE"
    assert audit_math(bill(100400, quantity=1, rate=100000))[1] == "issues"
    assert audit_math(bill(1001, quantity=1, rate="1000.50"))[1] == "ok"


def test_inclusive_and_mixed_tax():
    q = normalize_extracted_payload(dict(
        line_items=[dict(description="Oil incl GST", amount=1000)], subtotal=1000))
    assert audit_math(q)[1] == "ok"
    q = bill()
    q.line_items.append(LineItem(id="r2", description="Labour", amount=1000))
    q.tax_lines = [TaxLine(label="GST", rate_percent=r, amount=a) for r, a in [(5, 50), (18, 180)]]
    assert audit_math(q)[1] == "inconclusive"
    for tax in q.tax_lines:
        tax.taxable_base = Decimal(1000)
    assert audit_math(q)[1] == "ok"
    q.tax_lines[0].amount = Decimal(99)
    assert audit_math(q)[0][0].code == "TAX_RATE_MISMATCH"


def test_compare_indic_lower_empty_and_unmatched():
    assert not compare_quotes(bill(), bill()).findings
    assert "lower" in compare_quotes(bill(), bill(800)).summary
    other = bill()
    other.line_items[0].description = "फिल्टर"
    assert "confirm authorization" in compare_quotes(bill(), other).findings[0].message
    response = TestClient(app).post("/api/compare", json={
        "estimate": bill().model_dump(mode="json"), "final_bill": {}})
    assert response.status_code == 422


def test_decimal_kpis():
    audit = TestClient(app).post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()["audit"]
    assert audit["math_discrepancy_total"] == "400.00"
    assert audit["clarify_exposure_total"] == "15600.00"


def test_upload_never_uses_disk_cache(monkeypatch):
    from app.ratelimit import _http_budget_context

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    sample = (settings.samples_dir / "synthetic_garage" / "image.png").read_bytes()
    assert demo_cache_key(sample, "synthetic_garage", "vision", "test")
    assert not demo_cache_key(b"other", "synthetic_garage", "vision", "test")
    assert not demo_cache_key(sample, None, "vision", "test")
    sdk = Mock()
    sdk.doc_ai.get_status.return_value.status = "completed"
    sdk.doc_ai.get_results.return_value.result = {"line_items": []}
    monkeypatch.setattr(extract, "get_client", lambda: sdk)
    monkeypatch.setattr(extract, "time", Mock(perf_counter=lambda: 0))
    for name in ("cache_get", "cache_set"):
        monkeypatch.setattr(extract, name, Mock(side_effect=AssertionError("unexpected cache access")))
    with _http_budget_context():
        extract.run_extract(sample, "original.png", "image/png")
    assert sdk.doc_ai.extract.call_args.kwargs["file"][0][0] == "document.png"


def test_live_routes_obey_budget_and_reject_mixed_sources(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "max_uploads_per_ip_per_day", 0)
    client = TestClient(app)
    turn = dict(row_id="r1", row_description="Oil", user_text="Please explain")
    for path, body in [("audit", {}), ("rehearse/start", turn), ("rehearse/turn", turn)]:
        assert client.post("/api/" + path, json=body).status_code == 429
    for path in ("extract", "preflight", "analyze"):
        response = client.post("/api/" + path, files={"file": ("a.png", b"x", "image/png")},
                               data={"sample_id": "synthetic_garage"})
        assert response.status_code == 400
    assert client.post("/api/audit?sample_id=unknown", json={}).status_code == 400


def test_review_coverage_and_cost_sources():
    q = Quote(line_items=[LineItem(id=str(i), description="Oil", amount=10) for i in range(31)])
    flags, _ = map_decisions_to_flags(q, [], {})
    assert len(flags) == 31
    assert flags[-1].source == "abstain" and "first 30" in flags[-1].message
    assert make_event("Vision", "sarvam-vision", 0, source="cache", pages=1).est_cost_inr == 0
    assert make_event("Speech", "saaras:v4", 1).est_cost_inr is None


def test_landlord_overlap_is_specific_and_unique():
    res = TestClient(app).post("/api/analyze", data={"sample_id": "synthetic_landlord"})
    draft = res.json()["audit"]["whatsapp_drafts"]["en"]
    assert draft.count("Geyser servicing") == 1
    assert "general labour" not in draft
