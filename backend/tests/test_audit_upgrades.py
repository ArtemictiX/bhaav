from decimal import Decimal
from types import SimpleNamespace

from pathlib import Path
import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.india_rules import audit_india_rules, validate_gstin
from app.math_engine import audit_math
from app.ratelimit import check_and_increment_upload, reset_rate_limits
from app.sarvam.extract import normalize_extracted_payload
from app.schemas import LineItem, Quote, QuoteTerms, TaxLine
from app.telemetry import estimate_cost_inr


def _make_gstin(prefix14: str) -> str:
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for i, ch in enumerate(prefix14):
        val = chars.index(ch)
        prod = val * (2 if i % 2 == 1 else 1)
        total += (prod // 36) + (prod % 36)
    return prefix14 + chars[(36 - (total % 36)) % 36]


def test_gstin_checksum_and_state_code():
    valid = _make_gstin("29ABCDE1234F1Z")
    ok, err = validate_gstin(valid)
    assert ok is True and err is None

    # Tampered check digit fails Mod-36
    bad_check = valid[:-1] + ("0" if valid[-1] != "0" else "1")
    ok2, err2 = validate_gstin(bad_check)
    assert ok2 is False and "Mod-36" in (err2 or "")

    # Invalid state code 98 fails even with matching check digit
    bad_state = _make_gstin("98ABCDE1234F1Z")
    ok3, err3 = validate_gstin(bad_state)
    assert ok3 is False and "State code" in (err3 or "")

    # Bad structure fails
    ok4, _ = validate_gstin("NOTAGSTIN")
    assert ok4 is False


def test_invalid_gstin_rule_and_valid_gstin_clears():
    q_bad = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Brake pad", amount=Decimal("2000"))],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("360"))],
        gstin_present=True,
        gstin_valid=False,
    )
    assert any(r.code == "INVALID_GSTIN" for r in audit_india_rules(q_bad))

    q_ok = q_bad.model_copy(update={"gstin_valid": True})
    codes = [r.code for r in audit_india_rules(q_ok)]
    assert "INVALID_GSTIN" not in codes
    assert "GST_WITHOUT_GSTIN" not in codes


def test_composition_dealer_charging_gst_flagged():
    q = Quote(
        vendor_type="garage",
        document_type="Bill of Supply",
        line_items=[LineItem(id="r1", description="Oil filter", amount=Decimal("800"))],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("144"))],
        composition_declared=True,
    )
    rules = audit_india_rules(q)
    comp = [r for r in rules if r.code == "COMPOSITION_DEALER_GST"]
    assert len(comp) == 1
    assert comp[0].severity == "red"
    assert "Section 10(4)" in (comp[0].citation or "")

    # No GST charged -> no composition alert
    q_clean = q.model_copy(update={"tax_lines": []})
    assert not any(r.code == "COMPOSITION_DEALER_GST" for r in audit_india_rules(q_clean))


def test_auto_parts_28_percent_gst_post_sept_2025():
    q_single = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Clutch plate", amount=Decimal("5000"))],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("28"), amount=Decimal("1400"))],
        gstin_present=True,
    )
    assert any(r.code == "AUTO_PARTS_GST_28_POST_SEPT2025" for r in audit_india_rules(q_single))

    q_split = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Clutch plate", amount=Decimal("5000"))],
        tax_lines=[
            TaxLine(label="CGST", rate_percent=Decimal("14"), amount=Decimal("700")),
            TaxLine(label="SGST", rate_percent=Decimal("14"), amount=Decimal("700")),
        ],
        gstin_present=True,
    )
    assert any(r.code == "AUTO_PARTS_GST_28_POST_SEPT2025" for r in audit_india_rules(q_split))

    q_18 = q_single.model_copy(
        update={"tax_lines": [TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("900"))]}
    )
    assert not any(r.code == "AUTO_PARTS_GST_28_POST_SEPT2025" for r in audit_india_rules(q_18))


def test_no_raw_row_ids_in_rule_and_double_gst_messages():
    q = Quote(
        vendor_type="contractor",
        line_items=[
            LineItem(id="r1", description="2BHK Painting work lump sum", amount=Decimal("24000")),
            LineItem(id="r3", description="Waterproofing (incl. GST)", amount=Decimal("6000")),
        ],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("5400"))],
        gstin_present=False,
    )
    for r in audit_india_rules(q):
        assert " r1" not in r.message and " r3" not in r.message
        assert "Row(s) r" not in r.message
    math_findings, _ = audit_math(q)
    double_gst = [f for f in math_findings if f.code == "POSSIBLE_DOUBLE_GST"]
    assert len(double_gst) == 1
    assert "Waterproofing (incl. GST)" in double_gst[0].message
    assert "Row(s) r3" not in double_gst[0].message


def test_extract_annotations_parse_confidence_and_bbox():
    payload = {
        "vendor_type": "garage",
        "line_items": [
            {"description": "Misc consumables", "amount": "2400"},
            {"description": "Labour", "amount": "3200"},
        ],
    }
    annotations = {
        "line_items": [
            {
                "description": {"confidence": 0.91, "sources": [{"bbox_norm": [0.1, 0.3, 0.5, 0.35]}]},
                "amount": {"confidence": 0.68, "sources": [{"bbox_norm": [0.7, 0.3, 0.9, 0.35]}]},
            },
            {
                "description": {"confidence": 0.95, "sources": [{"region_norm": [0.1, 0.4, 0.85, 0.45]}]},
            },
        ]
    }
    quote = normalize_extracted_payload(payload, annotations=annotations)
    assert quote.line_items[0].confidence == 0.68
    assert quote.line_items[0].bbox_norm == [0.1, 0.3, 0.9, 0.35]
    assert quote.line_items[1].confidence == 0.95
    assert quote.line_items[1].bbox_norm == [0.1, 0.4, 0.85, 0.45]


def test_proxy_safe_rate_limit_and_global_circuit_breaker(monkeypatch):
    reset_rate_limits()
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "max_uploads_per_ip_per_day", 5)
    monkeypatch.setattr(settings, "max_daily_live_requests", 2)
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.1")

    req1 = SimpleNamespace(client=SimpleNamespace(host="10.0.0.1"), headers={"x-forwarded-for": "1.2.3.4"})
    req2 = SimpleNamespace(client=SimpleNamespace(host="10.0.0.1"), headers={"x-forwarded-for": "5.6.7.8"})
    check_and_increment_upload(req1)  # type: ignore[arg-type]
    check_and_increment_upload(req2)  # type: ignore[arg-type]
    with pytest.raises(HTTPException) as exc_info:
        check_and_increment_upload(req2)  # type: ignore[arg-type]
    assert exc_info.value.status_code == 429
    assert "Daily live demo budget" in exc_info.value.detail
    reset_rate_limits()


def test_telemetry_bulbul_and_saaras_cost_estimates():
    assert estimate_cost_inr("bulbul:v4-flash", chars=500) == 1.0
    assert estimate_cost_inr("bulbul:v3", chars=500) == 1.5
    assert estimate_cost_inr("saaras:v4", audio_secs=60.0) == 0.49


def test_verdict_speak_endpoint_hindi_and_english(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    client = TestClient(app)
    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()

    hi = client.post("/api/verdict/speak", json={"quote": sample["quote"], "lang": "hi-IN"})
    assert hi.status_code == 200
    hi_body = hi.json()
    assert "₹400" in hi_body["script"]
    assert "GSTIN" in hi_body["script"]
    assert hi_body["source"] == "recorded_sample"
    assert hi_body["audio_base64"]

    en = client.post("/api/verdict/speak", json={"quote": sample["quote"], "lang": "en-IN"})
    assert en.status_code == 200
    en_body = en.json()
    assert "₹400" in en_body["script"]
    assert "GSTIN" in en_body["script"]


def test_whatsapp_drafts_include_new_india_gst_rules():
    from app.whatsapp import build_whatsapp_drafts

    q = Quote(
        vendor_type="garage",
        document_type="Bill of Supply",
        line_items=[LineItem(id="r1", description="Clutch plate", amount=Decimal("5000"))],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("28"), amount=Decimal("1400"))],
        gstin_present=True,
        gstin_valid=False,
        composition_declared=True,
    )
    rules = audit_india_rules(q)
    drafts = build_whatsapp_drafts(q, [], rules, [], [])
    for key in ("en", "hi", "hinglish"):
        assert "18%" in drafts[key]
        assert "GSTIN" in drafts[key]
    assert "Composition Scheme" in drafts["en"]
    assert "कंपोजिशन स्कीम" in drafts["hi"]
    assert "Composition Scheme" in drafts["hinglish"]


# --- N1 Regression Tests: Conflicting Subtotal/Total Withholding & Shared Server Verdict ---

def test_n1_conflicting_subtotal_withholds_combined_rupee_claim_and_shares_verdict(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.math_engine import audit_totals, subtotal_conflicts_with_matching_total
    from app.sarvam.rehearse import is_valid_tts_script

    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    q = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(
                id="r1",
                description="Oil change",
                quantity=Decimal("1"),
                rate=Decimal("100"),
                amount=Decimal("100"),
            )
        ],
        subtotal_stated=Decimal("120"),
        total_stated=Decimal("100"),
        gstin_present=True,
    )
    findings, status = audit_math(q)
    codes = {f.code: f.delta for f in findings}
    assert codes["SUBTOTAL_MISMATCH"] == Decimal("20.00")
    assert codes["TOTAL_MISMATCH"] == Decimal("-20.00")
    assert status == "issues"
    assert subtotal_conflicts_with_matching_total(q, findings) is True

    totals = audit_totals(q, findings, [])
    assert totals["math_discrepancy_total"] is None
    assert totals["math_discrepancy_conflict"] is True

    client = TestClient(app)
    audit_resp = client.post("/api/audit", json=q.model_dump(mode="json"))
    assert audit_resp.status_code == 200
    audit_data = audit_resp.json()
    assert audit_data["math_discrepancy_total"] is None
    assert audit_data["math_discrepancy_conflict"] is True
    assert "40" not in audit_data["verdict_en"]
    assert "40" not in audit_data["verdict_hi"]
    assert "₹120" in audit_data["verdict_en"] and "₹100" in audit_data["verdict_en"]
    assert "₹120" in audit_data["verdict_hi"] and "₹100" in audit_data["verdict_hi"]
    assert is_valid_tts_script(audit_data["verdict_hi"], "hi-IN") is True

    # Spoken endpoint shares exact same server verdict in both EN and HI
    speak_en = client.post("/api/verdict/speak", json={"quote": q.model_dump(mode="json"), "lang": "en-IN"}).json()
    speak_hi = client.post("/api/verdict/speak", json={"quote": q.model_dump(mode="json"), "lang": "hi-IN"}).json()
    assert speak_en["script"] == audit_data["verdict_en"]
    assert speak_hi["script"] == audit_data["verdict_hi"]


def test_n1_multistage_row_and_subtotal_conflict_withholds_combined_sum():
    from app.math_engine import audit_totals

    q = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="r1", description="Plug", quantity=Decimal("2"), rate=Decimal("100"), amount=Decimal("250"))
        ],
        subtotal_stated=Decimal("300"),
        total_stated=Decimal("300"),
    )
    findings, _ = audit_math(q)
    totals = audit_totals(q, findings, [])
    assert totals["math_discrepancy_total"] is None
    assert totals["math_discrepancy_conflict"] is True


def test_n1_preserves_genuine_garage_400_finding(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    client = TestClient(app)
    res = client.post("/api/analyze", data={"sample_id": "synthetic_garage"})
    assert res.status_code == 200
    audit_data = res.json()["audit"]
    assert audit_data["math_discrepancy_total"] == "400.00"
    assert audit_data["math_discrepancy_conflict"] is False
    assert "₹400" in audit_data["verdict_en"]
    assert "₹400" in audit_data["verdict_hi"]


# --- N2 Regression Tests: Boolean-Only GSTIN Contract Across Extract, API, Cache & Smoke ---

def test_n2_no_raw_gstin_in_schema_quote_extract_cache_or_smoke(monkeypatch, tmp_path):
    import json
    from fastapi.testclient import TestClient
    from app.main import app
    from app.sarvam import extract as extract_mod
    from app import cache as cache_mod

    synthetic_gstin = _make_gstin("29ABCDE1234F1Z")

    # 1. Upstream schema never requests raw gstin
    assert "gstin" not in extract_mod.EXTRACT_SCHEMA["properties"]
    assert "gstin_present" in extract_mod.EXTRACT_SCHEMA["properties"]

    # 2. Quote schema drops any extra raw gstin field
    q_extra = Quote.model_validate(
        {
            "vendor_type": "garage",
            "line_items": [{"id": "r1", "description": "Oil", "amount": "500"}],
            "gstin": synthetic_gstin,
            "gstin_present": True,
        }
    )
    dumped = q_extra.model_dump()
    assert "gstin" not in dumped
    assert synthetic_gstin not in json.dumps(dumped)

    # 3. Normalizer strips stray raw gstin and retains boolean gstin_present only
    norm = normalize_extracted_payload(
        {
            "vendor_type": "garage",
            "line_items": [{"description": "Oil", "amount": "500"}],
            "gstin": synthetic_gstin,
        }
    )
    assert norm.gstin_present is True
    assert "gstin" not in norm.model_dump()
    assert synthetic_gstin not in json.dumps(norm.model_dump())

    # 4. Live run_extract strips stray raw gstin before cache_set and HTTP /api/extract response
    reset_rate_limits()
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)
    monkeypatch.setattr(type(settings), "cache_dir", property(lambda self: tmp_path / "cache"))
    monkeypatch.setattr(type(settings), "raw_fixtures_dir", property(lambda self: tmp_path / "raw"))

    class _FakeDocAI:
        def extract(self, **kwargs):
            assert '"gstin":' not in kwargs["schema"]
            assert kwargs["request_options"]["max_retries"] == 0
            return SimpleNamespace(job_id="j1", run_id="r1")

        def get_status(self, job_id, run_id=None, *, request_options):
            assert 0 < request_options["timeout_in_seconds"] <= 20
            return SimpleNamespace(status="completed")

        def get_results(self, job_id, run_id=None, format="json", *, request_options):
            assert request_options["max_retries"] == 0
            return SimpleNamespace(
                result={
                    "vendor_type": "garage",
                    "line_items": [{"description": "Oil", "amount": "500"}],
                    "gstin": synthetic_gstin,
                },
                annotations={"gstin": {"confidence": 0.9}},
                usage=SimpleNamespace(pages_succeeded=1),
            )

    monkeypatch.setattr(extract_mod, "get_client", lambda: SimpleNamespace(doc_ai=_FakeDocAI()))
    monkeypatch.setattr(extract_mod, "demo_cache_key", lambda *a, **kw: "unit_n2_cache_key")

    client = TestClient(app)
    resp = client.post("/api/extract", files={"file": ("bill.png", Path(__file__).parents[1].joinpath("fixtures/samples/synthetic_garage/image.png").read_bytes(), "image/png")})
    assert resp.status_code == 200
    body_text = resp.text
    assert synthetic_gstin not in body_text
    assert '"gstin":' not in body_text
    assert resp.json()["quote"]["gstin_present"] is True

    cached_file = cache_mod._path_for("unit_n2_cache_key")
    assert cached_file.exists()
    cached_text = cached_file.read_text(encoding="utf-8")
    assert synthetic_gstin not in cached_text
    assert '"gstin"' not in cached_text

    # 5. smoke_test._save_raw strips any stray raw gstin before saving raw artifact
    import sys
    scripts_dir = str(settings.samples_dir.parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import smoke_test

    saved = smoke_test._save_raw(
        "extract_n2_test",
        {"results": {"gstin": synthetic_gstin, "gstin_present": True, "note": f"Printed {synthetic_gstin}"}},
    )
    saved_text = saved.read_text(encoding="utf-8")
    assert synthetic_gstin not in saved_text
    assert '"gstin"' not in saved_text
    assert '"gstin_present": true' in saved_text
    assert "[REDACTED_GSTIN]" in saved_text


# --- N3 & N4 Regression Tests: Arithmetic Precedence, Unreadable Separation & Zero Row-ID Leaks ---

def test_n3_contractor_arithmetic_error_outranks_clear_and_surfaces_unreadable(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    client = TestClient(app)
    res = client.post("/api/analyze", data={"sample_id": "synthetic_contractor"})
    assert res.status_code == 200
    audit = res.json()["audit"]

    r2_flag = next(f for f in audit["row_flags"] if f["row_id"] == "r2")
    assert r2_flag["label"] == "math_mismatch"
    assert r2_flag["severity"] == "red"
    assert r2_flag["source"] == "deterministic"
    assert r2_flag["confidence"] is None

    # Unreadable 4th row surfaced explicitly alongside the ₹300 arithmetic error
    assert audit["math_discrepancy_total"] == "300.00"
    assert "₹300" in audit["verdict_en"]
    assert "unreadable" in audit["verdict_en"].lower()
    assert "₹300" in audit["verdict_hi"]
    assert "अपठनीय" in audit["verdict_hi"]

    # Pure math_mismatch row is not double-counted into clarify_exposure_total
    r4_flag = next(f for f in audit["row_flags"] if f["row_id"] == "r4")
    assert r4_flag["label"] == "unreadable"


def test_n4_no_raw_row_ids_in_human_facing_math_findings_across_all_samples(monkeypatch):
    import re
    from fastapi.testclient import TestClient
    from app.main import app

    monkeypatch.setattr(get_settings(), "bhaav_mode", "fixture")
    client = TestClient(app)
    for sample_id in ("synthetic_garage", "synthetic_landlord", "synthetic_contractor"):
        res = client.post("/api/analyze", data={"sample_id": sample_id})
        assert res.status_code == 200
        audit = res.json()["audit"]
        for mf in audit["math_findings"]:
            assert not re.search(r"\br[1-9]\d*\b", mf["message"]), f"Raw row ID leaked in {sample_id}: {mf['message']}"
        for rf in audit["rule_findings"]:
            assert not re.search(r"\br[1-9]\d*\b", rf["message"]), f"Raw row ID leaked in {sample_id}: {rf['message']}"
