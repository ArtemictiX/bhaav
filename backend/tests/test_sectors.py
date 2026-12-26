from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.diff_engine import compare_quotes
from app.main import app
from app.sarvam.extract import EXTRACT_SCHEMA, normalize_extracted_payload, strip_pii_fields
from app.schemas import Quote


api = TestClient(app)


def sample(sector):
    result = api.post("/api/analyze", data={"sample_id": f"synthetic_{sector}"})
    assert result.status_code == 200
    return result.json()


@pytest.mark.parametrize("name", [
    "Letter of credit fee", "Export credit insurance", "Credit card processing fee",
    "No discount on room", "Refund processing fee", "Letter of credit",
    "Rebate processing fee", "Cashback charges", "Buyback commission", "Concession fee", "No cashback",
])
def test_credit_instrument_or_service_fee_is_not_a_discount(name):
    q = normalize_extracted_payload({"line_items": [
        {"description": "Shipment", "amount": "1000"},
        {"description": name, "amount": "200"},
    ]})
    assert q.line_items[-1].item_type != "discount"
    assert compare_quotes(q, q).estimate_computed == Decimal("1200")


@pytest.mark.parametrize("fields", [
    {"line_items": [{"description": "USD450 freight", "amount": "450"}]},
    {"line_items": [{"raw_text": "Storage 200AED", "amount": "200"}]},
    {"line_items": [{"amount": "$100"}]}, {"line_items": [{"rate": "£10"}]},
    {"tax_lines": [{"taxable_base": "SGD 1000"}]}, {"discount": "€10"},
    {"total": "₹100 / USD 1"}, {"subtotal": "JPY 1000"},
])
def test_inr_header_cannot_override_foreign_money(fields):
    with pytest.raises(RuntimeError, match="billing currency"):
        normalize_extracted_payload({"currency": "INR", **fields})


def test_inr_rebate_and_part_code():
    q = normalize_extracted_payload({"currency": "INR", "line_items": [
        {"description": "USDM filter", "amount": "1000"},
        {"description": "Rebate", "amount": "200"},
    ]})
    assert compare_quotes(q, q).estimate_computed == Decimal("800")


def test_negative_bank_fee_held_for_review():
    q = normalize_extracted_payload({"vendor_type": "export", "currency": "INR", "line_items": [
        {"description": "Letter of credit fee", "amount": "-200"},
    ]})
    assert not q.line_items[0].readable
    with pytest.raises(ValueError, match="negative"):
        compare_quotes(q, q)


@pytest.mark.parametrize("currency", ["USD", "EUR", "MIXED", "UNKNOWN", ""])
def test_trade_ocr_does_not_guess_currency(currency):
    with pytest.raises(RuntimeError, match="INR"):
        normalize_extracted_payload({"vendor_type": "import", "currency": currency})


@pytest.mark.parametrize(("sector", "total", "difference", "code", "phrase"), [
    ("hospital", "106500.00", "0.00", "SEPARATE_CHARGE", "package"),
    ("import", "272000.00", "4500.00", "DUTY_PROOF", "receipt"),
    ("export", "215000.00", "3000.00", "ORIGIN_FEES", "terminal"),
])
def test_bill_audit_through_reply_and_practice(sector, total, difference, code, phrase):
    assert sector in EXTRACT_SCHEMA["properties"]["vendor_type"]["enum"]
    result = sample(sector)
    q, audit = result["quote"], result["audit"]
    assert q["vendor_type"] == sector and all(i["bbox_norm"] for i in q["line_items"])
    assert audit["item_sum"] == total
    assert audit["math_discrepancy_total"] == difference
    assert any(r["code"] == code and r["row_ids"] for r in audit["rule_findings"])
    assert any(phrase in r["text_en"] for r in audit["questions"])
    assert len(set(audit["whatsapp_drafts"].values())) == 3
    assert phrase in audit["whatsapp_drafts"]["en"]
    assert sector in audit["verdict_en"]
    assert not audit["quote_flags"]
    assert all("OEM" not in r["text_en"] for r in audit["questions"])
    flag = next(r for r in audit["row_flags"] if r["label"] == code.lower())
    row = next(i for i in q["line_items"] if i["id"] == flag["row_id"])
    for lang in ("en-IN", "hi-IN"):
        body = dict(vendor_type=sector, row_id=row["id"], row_description=row["description"],
                    row_amount=row["amount"], lang=lang, flag_label=flag["label"])
        opening = api.post("/api/rehearse/start", json=body).json()
        assert row["description"] in opening["vendor_reply"]
        turn = api.post("/api/rehearse/turn", json={**body, "user_text": opening["suggested_replies"][0]}).json()
        assert turn["meters"] and not turn["audio_base64"]
        assert not any(s in str([opening, turn]) for s in ["वर्कशॉप", "workshop", "OEM"])


def test_advance_and_edited_package_are_reconciled():
    result = sample("hospital")
    q = result["quote"]
    assert result["audit"]["credit_total"] == "25000.00"
    assert "package" in result["audit"]["verdict_en"]
    assert result["audit"]["math_status"] == "ok"
    assert compare_quotes(Quote(**q), Quote(**q)).final_computed == Decimal("81500")
    q["line_items"][0]["description"] = "Procedure fee"
    revised = api.post("/api/audit?sample_id=synthetic_hospital", json=q).json()
    assert all(f["label"] not in {"package_scope", "separate_charge"} for f in revised["row_flags"])
    assert "package" not in revised["whatsapp_drafts"]["en"]


def test_outside_package_is_not_itself_a_package():
    q = {"vendor_type": "hospital", "line_items": [
        {"id": "x", "description": "Room outside package", "quantity": "1", "rate": "500", "amount": "500"},
        {"id": "y", "description": "Nursing", "quantity": "1", "rate": "500", "amount": "500"},
    ]}
    audit = api.post("/api/audit", json=q).json()
    assert all(r["code"] not in {"SEPARATE_CHARGE", "PACKAGE_SCOPE"} for r in audit["rule_findings"])


def test_storage_arithmetic_takes_priority_then_free_days():
    result = sample("import")
    assert result["audit"]["row_flags"][2]["label"] == "math_mismatch"
    q = result["quote"]
    q["line_items"][2]["quantity"] = "4"
    revised = api.post("/api/audit", json=q).json()
    assert revised["math_status"] == "ok"
    assert revised["row_flags"][2]["label"] == "free_days"
    assert "free days" in revised["whatsapp_drafts"]["en"]


def test_unverified_hospital_charge_cannot_enter_vendor_reply():
    row = {"id": "r1", "description": "ICU room", "amount": "-300"}
    result = api.post("/api/audit", json={"line_items": [row], "vendor_type": "hospital"}).json()
    assert result["item_sum"] is None and result["math_status"] == "inconclusive"
    assert "ICU room" not in result["whatsapp_drafts"]["en"]
    assert not result["questions"]
    row["amount"] = "300"
    result = api.post("/api/audit", json={"line_items": [row], "vendor_type": "hospital"}).json()
    assert "billed days" in result["whatsapp_drafts"]["en"]


@pytest.mark.parametrize("sector", ["hospital", "import", "export"])
def test_sector_tax_base_must_be_printed(sector):
    q = {"vendor_type": sector, "line_items": [
        {"id": "r1", "description": "Service", "amount": "1000"},
        {"id": "r2", "description": "Advance paid", "item_type": "discount", "amount": "-200"},
    ], "tax_lines": [{"label": "Tax", "rate_percent": "5", "amount": "50"}], "total_stated": "850"}
    before = api.post("/api/audit", json=q).json()
    assert before["math_status"] == "inconclusive"
    assert [f["code"] for f in before["math_findings"]] == ["TAX_INCONCLUSIVE"]
    q["tax_lines"][0]["taxable_base"] = "1000"
    assert api.post("/api/audit", json=q).json()["math_status"] == "ok"
    q["tax_lines"][0]["taxable_base"] = "600"
    assert api.post("/api/audit", json=q).json()["math_discrepancy_total"] == "20.00"


def test_sector_identifiers_dropped_even_with_key_variants():
    data = {"patient_name": "private", "policyNumber": "private", "rows": [
        {"UHID": "private", "diagnosis": "private", "bill_of_lading": "private", "amount": "500"},
    ]}
    assert strip_pii_fields(data) == {"rows": [{"amount": "500"}]}
