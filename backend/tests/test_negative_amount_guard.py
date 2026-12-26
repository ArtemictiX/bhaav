from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.diff_engine import compare_quotes
from app.main import app
from app.math_engine import audit_math, audit_totals
from app.sarvam.decisions import _build_audit_questions, map_decisions_to_flags
from app.sarvam.extract import infer_item_type, normalize_extracted_payload
from app.schemas import LineItem, Quote, TaxLine

client = TestClient(app)


def test_ocr_ambiguous_negative_charge_preserved_and_held_for_review():
    """Exact reproduction: Oil 1000 + Labour -200, printed 800 must NOT silently sum to 800."""
    quote = normalize_extracted_payload(
        {
            "document_type": "estimate",
            "vendor_type": "garage",
            "line_items": [
                {"description": "Oil", "amount": "1000"},
                {"description": "Labour", "amount": "-200", "raw_text": "Labour -200"},
            ],
            "subtotal": "800",
            "total": "800",
        }
    )

    assert len(quote.line_items) == 2
    oil, labour = quote.line_items
    assert oil.readable is True
    assert labour.item_type == "labour"
    # Preserve the signed value verbatim so the user sees what OCR read.
    assert labour.amount == Decimal("-200")
    assert labour.readable is False

    findings, status = audit_math(quote)
    assert status == "inconclusive"
    codes = [f.code for f in findings]
    assert "NEGATIVE_AMOUNT_REVIEW" in codes
    assert "SUBTOTAL_INCONCLUSIVE" in codes
    assert "SUBTOTAL_MISMATCH" not in codes

    neg_finding = next(f for f in findings if f.code == "NEGATIVE_AMOUNT_REVIEW")
    assert neg_finding.row_ids == [labour.id]
    assert neg_finding.actual == Decimal("-200.00")

    # Prism must never be asked to bless an ambiguous negative charge.
    prism_qs = _build_audit_questions(quote)
    assert f"{labour.id}_flag" not in prism_qs
    assert f"{oil.id}_flag" in prism_qs

    row_flags, _ = map_decisions_to_flags(quote, findings, {})
    by_id = {f.row_id: f for f in row_flags}
    assert by_id[labour.id].label == "check_negative"
    assert by_id[labour.id].severity == "amber"
    assert by_id[labour.id].source == "deterministic"

    totals = audit_totals(quote, findings, row_flags)
    assert totals["item_sum"] is None
    assert totals["clarify_exposure_total"] == Decimal("0.00")


def test_direct_api_audit_and_compare_block_ambiguous_negative_even_when_readable_true():
    """Direct API submissions with readable=True on Labour -200 must still hold for review."""
    payload = {
        "document_type": "estimate",
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Oil", "amount": "1000", "item_type": "part", "readable": True},
            {"id": "r2", "description": "Labour", "amount": "-200", "item_type": "labour", "readable": True},
        ],
        "subtotal_stated": "800",
        "tax_lines": [],
        "discount": None,
        "total_stated": "800",
        "gstin_present": None,
        "terms": {},
        "language": "en-IN",
    }

    res = client.post("/api/audit", json=payload)
    assert res.status_code == 200
    body = res.json()
    assert body["math_status"] == "inconclusive"
    assert body["item_sum"] is None
    assert body["clarify_exposure_total"] == "0.00"
    assert any(f["code"] == "NEGATIVE_AMOUNT_REVIEW" and f["actual"] == "-200.00" for f in body["math_findings"])
    assert any(f["code"] == "SUBTOTAL_INCONCLUSIVE" for f in body["math_findings"])
    r2_flag = next(f for f in body["row_flags"] if f["row_id"] == "r2")
    assert r2_flag["label"] == "check_negative"
    assert r2_flag["severity"] == "amber"
    # WhatsApp composer should not accuse the vendor of a vague charge over a local OCR sign check.
    assert not any(p["id"].startswith("row:r2:") for p in body["whatsapp_composer"]["points"])

    # Compare must refuse to produce a clean -200 diff when either bill has an ambiguous negative.
    clean_est = {
        **payload,
        "line_items": [
            {"id": "e1", "description": "Oil", "amount": "1000", "item_type": "part", "readable": True},
            {"id": "e2", "description": "Labour", "amount": "200", "item_type": "labour", "readable": True},
        ],
        "subtotal_stated": "1200",
        "total_stated": "1200",
    }
    cmp_res = client.post("/api/compare", json={"estimate": clean_est, "final_bill": payload})
    assert cmp_res.status_code == 422
    assert "negative" in cmp_res.json()["detail"].lower()


def test_editable_row_recovery_positive_edit_and_credit_conversion():
    """Users can recover either by editing -200 -> 200 or converting the row to a credit/discount."""
    base = {
        "document_type": "estimate",
        "vendor_type": "garage",
        "line_items": [
            {"id": "r1", "description": "Oil", "amount": "1000", "item_type": "part", "readable": True},
            {"id": "r2", "description": "Labour", "amount": "200", "item_type": "labour", "readable": True},
        ],
        "subtotal_stated": "800",
        "tax_lines": [],
        "discount": None,
        "total_stated": "800",
        "gstin_present": None,
        "terms": {},
        "language": "en-IN",
    }

    # Path A: User corrects misread -200 to +200 -> catches ₹400 subtotal discrepancy.
    res_pos = client.post("/api/audit", json=base)
    assert res_pos.status_code == 200
    body_pos = res_pos.json()
    assert body_pos["math_status"] == "issues"
    assert body_pos["item_sum"] == "1200.00"
    assert any(f["code"] == "SUBTOTAL_MISMATCH" and f["delta"] == "-400.00" for f in body_pos["math_findings"])

    # Path B: User confirms -200 is a legitimate credit/discount (item_type='discount') -> reconciles cleanly.
    credit_payload = {
        **base,
        "line_items": [
            {"id": "r1", "description": "Oil", "amount": "1000", "item_type": "part", "readable": True},
            {"id": "r2", "description": "Labour credit", "amount": "-200", "item_type": "discount", "readable": True},
        ],
    }
    res_disc = client.post("/api/audit", json=credit_payload)
    assert res_disc.status_code == 200
    body_disc = res_disc.json()
    assert body_disc["math_status"] == "ok"
    assert body_disc["item_sum"] == "1000.00"
    assert body_disc["math_findings"] == []


@pytest.mark.parametrize(
    ("desc", "expected"),
    [
        ("Loyalty discount", "discount"),
        ("Credit note adjustment", "discount"),
        ("Less: advance paid", "discount"),
        ("Old part credit", "discount"),
        ("Refund adjustment", "discount"),
        ("One month rent painting deduction", "part"),  # Landlord charge, NOT a discount
        ("Labour", "labour"),
    ],
)
def test_infer_item_type_distinguishes_credits_from_charges(desc: str, expected: str):
    assert infer_item_type(desc) == expected


def test_ocr_preserves_legitimate_credit_and_discount_rows():
    quote = normalize_extracted_payload(
        {
            "document_type": "invoice",
            "vendor_type": "garage",
            "line_items": [
                {"description": "Engine oil", "amount": "1000"},
                {"description": "Old part credit", "amount": "-200"},
            ],
            "subtotal": "1000",
            "total": "800",
        }
    )
    assert quote.line_items[1].item_type == "discount"
    assert quote.line_items[1].readable is True
    assert quote.line_items[1].amount == Decimal("-200")
    findings, status = audit_math(quote)
    assert findings == []
    assert status == "ok"


def test_valid_discount_row_no_double_deduction_gross_net_and_header_duplicate():
    # 1. Gross subtotal + discount row + matching summary discount -> deduplicated (no double deduction).
    q_dup = Quote(
        line_items=[
            LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="r2", description="Discount", amount=Decimal("-200"), item_type="discount"),
        ],
        subtotal_stated=Decimal("1000"),
        discount=Decimal("200"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("144"))],
        total_stated=Decimal("944"),
    )
    findings, status = audit_math(q_dup)
    assert findings == []
    assert status == "ok"

    # 2. Net subtotal already includes discount row -> do not deduct a second time.
    q_net = Quote(
        line_items=[
            LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="r2", description="Discount", amount=Decimal("-200"), item_type="discount"),
        ],
        subtotal_stated=Decimal("800"),
        discount=None,
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("144"))],
        total_stated=Decimal("944"),
    )
    findings_net, status_net = audit_math(q_net)
    assert findings_net == []
    assert status_net == "ok"

    # 3. Negative summary quote.discount alone subtracts 200 (never adds 200).
    q_neg_hdr = Quote(
        line_items=[LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part")],
        subtotal_stated=Decimal("1000"),
        discount=Decimal("-200"),
        total_stated=Decimal("800"),
    )
    findings_hdr, status_hdr = audit_math(q_neg_hdr)
    assert findings_hdr == []
    assert status_hdr == "ok"

    # 4. Discount row qty * rate with signed amount (-200 vs rate 200) does not false-flag.
    q_disc_qty = Quote(
        line_items=[
            LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(
                id="r2",
                description="Discount",
                quantity=Decimal("1"),
                rate=Decimal("200"),
                amount=Decimal("-200"),
                item_type="discount",
            ),
        ],
        subtotal_stated=Decimal("1000"),
        total_stated=Decimal("800"),
    )
    findings_dq, status_dq = audit_math(q_disc_qty)
    assert findings_dq == []
    assert status_dq == "ok"


def test_conflicting_row_and_summary_discounts_flagged_in_audit_and_compare():
    q_conflict = Quote(
        line_items=[
            LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="r2", description="Discount", amount=Decimal("-200"), item_type="discount"),
        ],
        subtotal_stated=Decimal("1000"),
        discount=Decimal("300"),
        total_stated=Decimal("800"),
    )
    findings, status = audit_math(q_conflict)
    assert status == "inconclusive"
    assert any(f.code == "DISCOUNT_CONFLICT" for f in findings)

    cmp_res = compare_quotes(q_conflict, q_conflict)
    assert cmp_res.has_conflict is True
    assert cmp_res.total_delta is None
    assert any(f.code == "DISCOUNT_CONFLICT" for f in cmp_res.findings)


def test_compare_valid_discounts_across_sign_conventions_and_reduction():
    est = Quote(
        line_items=[
            LineItem(id="e1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="e2", description="Loyalty discount", amount=Decimal("200"), item_type="discount"),
        ],
        subtotal_stated=Decimal("1000"),
        discount=Decimal("200"),
        total_stated=Decimal("800"),
    )
    final_same = Quote(
        line_items=[
            LineItem(id="f1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="f2", description="Loyalty discount", amount=Decimal("-200"), item_type="discount"),
        ],
        subtotal_stated=Decimal("800"),
        total_stated=Decimal("800"),
    )
    res_same = compare_quotes(est, final_same)
    assert res_same.has_conflict is False
    assert res_same.total_delta == Decimal("0.00")
    assert res_same.findings == []

    final_smaller_discount = Quote(
        line_items=[
            LineItem(id="f1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="f2", description="Loyalty discount", amount=Decimal("-100"), item_type="discount"),
        ],
        subtotal_stated=Decimal("1000"),
        total_stated=Decimal("900"),
    )
    res_red = compare_quotes(est, final_smaller_discount)
    assert res_red.has_conflict is False
    assert res_red.total_delta == Decimal("100.00")
    assert any(f.code == "TOTAL_CREEP" and f.delta == Decimal("100.00") for f in res_red.findings)


def test_negative_rate_qty_tax_and_stated_totals_require_review():
    # Negative quantity on a discount row is still invalid/ambiguous.
    q_neg_qty = Quote(
        line_items=[
            LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part"),
            LineItem(id="r2", description="Discount", quantity=Decimal("-1"), amount=Decimal("-200"), item_type="discount"),
        ],
        total_stated=Decimal("800"),
    )
    findings_q, status_q = audit_math(q_neg_qty)
    assert status_q == "inconclusive"
    assert any(f.code == "NEGATIVE_AMOUNT_REVIEW" for f in findings_q)
    with pytest.raises(ValueError, match="negative"):
        compare_quotes(q_neg_qty, q_neg_qty)

    # Negative tax amount requires review.
    q_neg_tax = Quote(
        line_items=[LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part")],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("-180"))],
        total_stated=Decimal("820"),
    )
    findings_t, status_t = audit_math(q_neg_tax)
    assert status_t == "inconclusive"
    assert any(f.code == "NEGATIVE_AMOUNT_REVIEW" for f in findings_t)
    with pytest.raises(ValueError, match="negative"):
        compare_quotes(q_neg_tax, q_neg_tax)

    # Negative stated total requires review.
    q_neg_tot = Quote(
        line_items=[LineItem(id="r1", description="Oil", amount=Decimal("1000"), item_type="part")],
        total_stated=Decimal("-800"),
    )
    findings_tot, status_tot = audit_math(q_neg_tot)
    assert status_tot == "inconclusive"
    assert any(f.code == "NEGATIVE_AMOUNT_REVIEW" for f in findings_tot)
    with pytest.raises(ValueError, match="negative"):
        compare_quotes(q_neg_tot, q_neg_tot)
