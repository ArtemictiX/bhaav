from decimal import Decimal

from app.diff_engine import compare_quotes
from app.schemas import LineItem, Quote, TaxLine


def test_compare_catches_unapproved_item_and_price_creep():
    est = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="e1", description="Clutch overhaul", quantity=Decimal("1"), rate=Decimal("8500"), amount=Decimal("8500")),
            LineItem(id="e2", description="Labour", quantity=Decimal("1"), rate=Decimal("3200"), amount=Decimal("3200")),
        ],
        total_stated=Decimal("11700"),
    )
    final = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="f1", description="Clutch overhaul", quantity=Decimal("1"), rate=Decimal("8500"), amount=Decimal("8500")),
            LineItem(id="f2", description="Labour", quantity=Decimal("1"), rate=Decimal("4000"), amount=Decimal("4000")),
            LineItem(id="f3", description="Engine flush spray", quantity=Decimal("1"), rate=Decimal("1450"), amount=Decimal("1450")),
        ],
        total_stated=Decimal("13950"),
    )
    res = compare_quotes(est, final)
    assert res.total_delta == Decimal("2250")
    codes = [f.code for f in res.findings]
    assert "UNAPPROVED_NEW_ITEM" in codes
    assert "PRICE_CREEP" in codes
    assert "TOTAL_CREEP" in codes


def test_compare_clean_matching_bills():
    q = Quote(
        line_items=[
            LineItem(id="r1", description="Brake pad replacement", quantity=Decimal("1"), rate=Decimal("2200"), amount=Decimal("2200")),
        ],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("396"))],
        total_stated=Decimal("2596"),
    )
    res = compare_quotes(q, q)
    assert res.total_delta == Decimal("0")
    assert res.findings == []
