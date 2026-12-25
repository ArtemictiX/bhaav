from decimal import Decimal

from app.india_rules import audit_india_rules
from app.schemas import LineItem, Quote, RowFlag, TaxLine


def test_gst_without_gstin_flagged():
    quote = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Brake pads", amount=Decimal("2500"), item_type="part")],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("450"))],
        gstin_present=False,
    )
    rules = audit_india_rules(quote)
    codes = [r.code for r in rules]
    assert "GST_WITHOUT_GSTIN" in codes


def test_gst_with_gstin_not_flagged():
    quote = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Brake pads", amount=Decimal("2500"), item_type="part")],
        tax_lines=[TaxLine(label="GST", rate_percent=Decimal("18"), amount=Decimal("450"))],
        gstin_present=True,
    )
    rules = audit_india_rules(quote)
    assert not any(r.code == "GST_WITHOUT_GSTIN" for r in rules)


def test_asc_optional_addon_flagged():
    quote = Quote(
        vendor_type="garage",
        line_items=[
            LineItem(id="r1", description="Engine oil change", amount=Decimal("3000"), item_type="part"),
            LineItem(id="r2", description="Engine flush & silencer coating", amount=Decimal("1800"), item_type="fee"),
        ],
    )
    rules = audit_india_rules(quote)
    addon = [r for r in rules if r.code == "ASC_OPTIONAL_ADDON"]
    assert len(addon) == 1
    assert addon[0].row_ids == ["r2"]


def test_landlord_blanket_deposit_deduction_flagged():
    quote = Quote(
        vendor_type="landlord",
        line_items=[
            LineItem(id="r1", description="One month rent painting deduction", amount=Decimal("28000"), item_type="fee"),
        ],
    )
    rules = audit_india_rules(quote)
    dep = [r for r in rules if r.code == "UNITEMIZED_DEPOSIT_DEDUCTION"]
    assert len(dep) == 1
    assert "Transfer of Property Act" in (dep[0].citation or "")


def test_contractor_missing_spec_flagged():
    quote = Quote(
        vendor_type="contractor",
        line_items=[
            LineItem(id="r1", description="2BHK Painting work lump sum", amount=Decimal("24000"), item_type="labour"),
        ],
    )
    rules = audit_india_rules(quote)
    assert any(r.code == "CONTRACTOR_MISSING_SPEC" for r in rules)
    assert any(r.code == "CONSUMER_ITEMIZED_RIGHT" for r in rules)


def test_contractor_with_brand_and_sqft_not_flagged():
    quote = Quote(
        vendor_type="contractor",
        line_items=[
            LineItem(
                id="r1",
                description="Asian Paints Royale 2 coats painting work",
                quantity=Decimal("1000"),
                unit="sqft",
                rate=Decimal("24"),
                amount=Decimal("24000"),
                item_type="labour",
            ),
        ],
    )
    rules = audit_india_rules(quote)
    assert not any(r.code == "CONTRACTOR_MISSING_SPEC" for r in rules)


def test_consumer_itemized_right_from_prism_flag():
    quote = Quote(
        vendor_type="other",
        line_items=[LineItem(id="r1", description="Service package", amount=Decimal("4000"), item_type="fee")],
    )
    flags = [
        RowFlag(row_id="r1", label="vague_lump_sum", severity="amber", confidence=0.85, message="vague", source="fixture")
    ]
    rules = audit_india_rules(quote, flags)
    itemized = [r for r in rules if r.code == "CONSUMER_ITEMIZED_RIGHT"]
    assert len(itemized) == 1
    assert "Consumer Protection Act, 2019" in (itemized[0].citation or "")
