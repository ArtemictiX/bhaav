from decimal import Decimal

from app.math_engine import audit_math, audit_totals
from app.schemas import LineItem, Quote, TaxLine


def test_manual_item_sum_excludes_tax_and_discount():
    q = Quote(vendor_type="other", line_items=[
        LineItem(id="r1", description="Repair", amount=Decimal("100.05")),
        LineItem(id="r2", description="Tax", item_type="tax", amount=Decimal("10")),
        LineItem(id="r3", description="Discount", item_type="discount", amount=Decimal("5")),
    ])
    assert audit_totals(q, [], [])["item_sum"] == Decimal("100.05")


def test_no_partial_item_sum():
    q = Quote(vendor_type="other", line_items=[])
    assert audit_totals(q, [], [])["item_sum"] is None
    q.line_items.append(LineItem(id="r1", description="Repair", amount=Decimal("100")))
    q.line_items.append(LineItem(id="r2", description="Unknown", amount=None))
    assert audit_totals(q, [], [])["item_sum"] is None
    q.line_items[1].amount = Decimal("25")
    q.line_items[1].readable = False
    assert audit_totals(q, [], [])["item_sum"] is None


def test_canonical_demo_quote_subtotal_mismatch():
    quote = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="r1", description="Clutch overhaul", quantity=Decimal("1"), rate=Decimal("8500"), amount=Decimal("8500"), item_type="part"),
            LineItem(id="r2", description="Labour", quantity=Decimal("1"), rate=Decimal("3200"), amount=Decimal("3200"), item_type="labour"),
            LineItem(id="r3", description="Misc consumables", amount=Decimal("2400"), item_type="fee"),
            LineItem(id="r4", description="Clutch fitting", quantity=Decimal("1"), rate=Decimal("1500"), amount=Decimal("1500"), item_type="labour"),
        ],
        subtotal_stated=Decimal("16000"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("2880"))],
        total_stated=Decimal("18880"),
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    sub_findings = [f for f in findings if f.code == "SUBTOTAL_MISMATCH"]
    assert len(sub_findings) == 1
    assert sub_findings[0].expected == Decimal("15600")
    assert sub_findings[0].actual == Decimal("16000")
    assert sub_findings[0].delta == Decimal("400")
    assert sub_findings[0].severity == "red"


def test_clean_quote_no_findings():
    quote = Quote(
        vendor_type="contractor",
        line_items=[
            LineItem(id="r1", description="Asian Paints Apex 20L", quantity=Decimal("2"), rate=Decimal("4500"), amount=Decimal("9000"), item_type="part"),
            LineItem(id="r2", description="Painting labour", quantity=Decimal("500"), rate=Decimal("12"), amount=Decimal("6000"), item_type="labour"),
        ],
        subtotal_stated=Decimal("15000"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("2700"))],
        discount=Decimal("500"),
        # Wait: tax on (15000 - 500) = 14500 * 18% = 2610
        total_stated=Decimal("17200"),
    )
    quote.tax_lines = [TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("2610"))]
    quote.total_stated = Decimal("17110")
    findings, status = audit_math(quote)
    assert findings == []
    assert status == "ok"


def test_row_arithmetic_mismatch():
    quote = Quote(
        line_items=[
            LineItem(id="r1", description="Engine oil 1L", quantity=Decimal("4"), rate=Decimal("650"), amount=Decimal("2900"), item_type="part"),
        ],
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    assert len(findings) == 1
    assert findings[0].code == "ROW_ARITHMETIC_MISMATCH"
    assert findings[0].expected == Decimal("2600")
    assert findings[0].delta == Decimal("300")
    assert findings[0].row_ids == ["r1"]


def test_unreadable_row_makes_subtotal_inconclusive():
    quote = Quote(
        line_items=[
            LineItem(id="r1", description="Clutch overhaul", amount=Decimal("8500"), item_type="part", readable=True),
            LineItem(id="r2", description="Smudged entry", amount=None, item_type="unknown", readable=False),
        ],
        subtotal_stated=Decimal("10000"),
    )
    findings, status = audit_math(quote)
    assert status == "inconclusive"
    codes = [f.code for f in findings]
    assert "SUBTOTAL_INCONCLUSIVE" in codes
    assert "SUBTOTAL_MISMATCH" not in codes


def test_duplicate_row_detected():
    quote = Quote(
        line_items=[
            LineItem(id="r1", description="Wheel alignment!", amount=Decimal("800"), item_type="labour"),
            LineItem(id="r2", description="  wheel   alignment ", amount=Decimal("800"), item_type="labour"),
        ],
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    dup = [f for f in findings if f.code == "DUPLICATE_ROW"]
    assert len(dup) == 1
    assert dup[0].row_ids == ["r1", "r2"]
    assert dup[0].delta == Decimal("800")


def test_tax_rate_mismatch():
    quote = Quote(
        line_items=[LineItem(id="r1", description="AC service", amount=Decimal("10000"), item_type="labour")],
        subtotal_stated=Decimal("10000"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("2200"))],
        total_stated=Decimal("12200"),
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    tax_err = [f for f in findings if f.code == "TAX_RATE_MISMATCH"]
    assert len(tax_err) == 1
    assert tax_err[0].expected == Decimal("1800")
    assert tax_err[0].delta == Decimal("400")


def test_double_gst_duplicate_tax_lines():
    quote = Quote(
        line_items=[LineItem(id="r1", description="AC unit", amount=Decimal("30000"), item_type="part")],
        subtotal_stated=Decimal("30000"),
        tax_lines=[
            TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("5400")),
            TaxLine(label="gst", rate_percent=Decimal("18"), amount=Decimal("5400")),
        ],
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    assert any(f.code == "POSSIBLE_DOUBLE_GST" for f in findings)


def test_double_gst_inclusive_row_plus_tax_line():
    quote = Quote(
        line_items=[LineItem(id="r1", description="Service package (incl. GST)", amount=Decimal("5000"), item_type="labour")],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("900"))],
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    dg = [f for f in findings if f.code == "POSSIBLE_DOUBLE_GST"]
    assert len(dg) == 1
    assert dg[0].row_ids == ["r1"]


def test_total_mismatch_detected():
    quote = Quote(
        line_items=[LineItem(id="r1", description="Repair", amount=Decimal("5000"), item_type="labour")],
        subtotal_stated=Decimal("5000"),
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("900"))],
        total_stated=Decimal("6400"),
    )
    findings, status = audit_math(quote)
    assert status == "issues"
    tot = [f for f in findings if f.code == "TOTAL_MISMATCH"]
    assert len(tot) == 1
    assert tot[0].expected == Decimal("5900")
    assert tot[0].delta == Decimal("500")
