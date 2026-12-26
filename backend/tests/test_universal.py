"""Offline coverage for sector routing, scope changes and the service-to-billing handover."""
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.sarvam.extract import _check_currency
from app.sarvam.samvaad import _canonical, safe_turn
from app.sarvam.samvaad_prompts import briefing, Scenario
from app.schemas import Quote
from app.sectors import detect_sector, resolve_sector, sector_checks

client = TestClient(app)


def doc(text="Service charge", amount="2000", **extras):
    return {"line_items": [{"id": "a", "description": text, "amount": amount}], **extras}


@pytest.mark.parametrize("label, expected", [
    ("Engine oil", "garage"), ("security deposit", "landlord"), ("wall putty", "contractor"),
    ("अस्पताल", "hospital"), ("Bill of entry", "import"), ("Shipping bill", "export"),
    ("वायरिंग", "electrician"), ("Display replacement", "electronics"), ("CBC test", "lab"),
    ("Plumbing", "home_service"), ("Grocery", "retail"), ("Tablet strip", "pharmacy"),
    ("Buffet", "caterer"), ("Job card", "general"), ("Service charge", "general"),
    ("export credit insurance", "general"), ("Pharmacy hospital package", "general"),
])
def test_category_and_voice_agree(label, expected):
    assert detect_sector([label])[0] == expected
    for style in ("English", "Hindi", "Hinglish"):
        for play in ("customer", "desk"):
            v = briefing(Scenario(sector=expected, language=style, play=play))
            assert v["sector"] == expected
            assert v["opening"] and len(v["allowed_replies"].splitlines()) >= 6


def test_auto_follows_edits_and_ignores_old_ocr_unreadable_and_credits():
    data = doc("Switchboard", vendor_type="other")
    row = data["line_items"][0]
    row["raw_text"] = "hospital"
    assert client.post("/api/audit", json=data).json()["resolved_sector"] == "electrician"
    row["description"] = "Pharmacy"
    assert client.post("/api/audit", json=data).json()["resolved_sector"] == "pharmacy"
    data["vendor_type"] = "general"
    assert client.post("/api/audit", json=data).json()["resolved_sector"] == "general"
    data["vendor_type"] = "other"
    for patch in [{"readable": False}, {"item_type": "discount"}, {"amount": "-10"}]:
        assert resolve_sector(Quote(line_items=[row | patch]))[0].vendor_type == "general"


@pytest.mark.parametrize("sector", ["garage", "contractor", "landlord", "pharmacy", "general"])
def test_generic_fee_takes_priority_over_default_industry_answers(sector):
    data = doc(vendor_type=sector)
    assert sector_checks(Quote(**data)) == {"a": "service_scope"}
    result = client.post("/api/audit", json=data).json()
    assert result["row_flags"][0]["label"] == "service_scope"


def test_price_only_job_card_does_not_mislabel_rows_as_incomplete():
    data = client.post("/api/audit", json=doc("Pharmacy")).json()
    assert "bill" in data["verdict_en"] and "no separate total" in data["verdict_en"]
    assert "अधूरी" not in data["verdict_hi"]
    incomplete = client.post("/api/audit", json=doc(amount=None)).json()
    assert "incomplete" in incomplete["verdict_en"]


def test_mixed_trade_labels_do_not_remove_inr_requirement():
    data = doc("Hospital import clearance")
    with pytest.raises(RuntimeError, match="currency"):
        _check_currency(data)
    _check_currency(data | {"currency": "INR"})


def test_service_handoff_preserves_time_limit_and_privacy():
    data = doc("Private text service charge", "1,999.90")
    note = client.post("/api/service-note", json={
        "quote": data, "ready_by": "16:00", "extra_limit": "0.10"}).json()
    assert note["ceiling"] == "2000.00" and note["baseline"] == "1999.90"
    assert all(s in note["message"] for s in ["line 1", "16:00", "₹2000.00", "billing"])
    assert "Private text" not in note["message"]


@pytest.mark.parametrize("patch", [{"extra_limit": "-1"}, {"extra_limit": "2.001"},
                                    {"extra_limit": "abc"}, {"extra_limit": "4,00"},
                                    {"ready_by": "24:00"}, {"ready_by": "16:60"},
                                    {"quote": doc(total_stated="2000.01")},
                                    {"quote": doc(amount="-23")}, {"quote": doc(amount=None)},
                                    {"quote": {"line_items": []}},
                                    {"quote": doc(tax_lines=[{"label": "GST"}])}])
def test_block_uncertain_service_limits(patch):
    req = {"quote": doc(), "extra_limit": "0"} | patch
    assert client.post("/api/service-note", json=req).status_code == 422


def test_credit_counted_once_and_conflicts_hold_limit():
    q = doc(discount="100")
    q["line_items"].append({"id": "b", "description": "Discount", "item_type": "discount", "amount": "-100"})
    req = {"quote": q, "extra_limit": "0"}
    assert client.post("/api/service-note", json=req).json()["ceiling"] == "1900.00"
    q["discount"] = "90"
    assert client.post("/api/service-note", json=req).status_code == 422


def test_same_total_new_visit_fee_still_needs_documentation():
    fixture = Path(__file__).parents[1] / "fixtures/compare/service_visit.json"
    req = json.loads(fixture.read_text(encoding="utf-8"))
    result = client.post("/api/compare", json=req | {"extra_limit": "0"}).json()
    assert result["above_limit"] == "0.00" and result["scope_rows"] == [3]
    assert "line 3" in result["billing_question"] and "approval" in result["billing_question"]


@pytest.mark.parametrize("amount, over", [("2100.01", "0.01"), ("2100", "0.00"), ("1950", "0.00")])
def test_user_tolerance_never_approves_changes(amount, over):
    req = {"estimate": doc(), "final_bill": doc(amount=amount), "extra_limit": "100"}
    result = client.post("/api/compare", json=req).json()
    assert result["above_limit"] == over
    assert result["scope_rows"] == ([] if amount == "1950" else [1])
    req["final_bill"]["total_stated"] = "3000"
    result = client.post("/api/compare", json=req).json()
    assert result["has_conflict"] and result["above_limit"] is None and result["review_limit"] is None


@pytest.mark.parametrize("style,ack", [("English", "I see"), ("Hindi", "जी"), ("Hinglish", "Okay")])
def test_adaptive_speech_stays_in_authorised_phrases(style, ack):
    v = briefing(Scenario(sector="pharmacy", language=style, play="customer"))
    lines = v["allowed_replies"].splitlines()
    allowed = {_canonical(s): s for s in lines}
    a, b, c = lines[:3]
    assert safe_turn(f"{ack}! {b} {a}", allowed)
    for text in [v["opening"], f"{a} {a}", f"{a} {b} {c}", f"{a} ₹४००", f"{a} four hundred",
                 f"{a} चार सौ", f"Never {b}", f"{a} refunded", f"{a} 1.00", f"{a} ₹"]:
        assert not safe_turn(text, allowed)
