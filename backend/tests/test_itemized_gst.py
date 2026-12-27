from decimal import Decimal as D

import pytest

from app.math_engine import audit_math, audit_totals
from app.schemas import LineItem, Quote, TaxLine
from app.sarvam.extract import normalize_extracted_payload


@pytest.mark.parametrize(("name", "raw", "readable"), [
    ("900mm", "ಫ್ಯಾನ್ 900mm 2 PCS 400", False),
    ("900mm", "ಫ್ಯಾನ್ 900 MM 2 PCS 400", False),
    ("500 gm", "चाय पत्ती 500gm 1 PKT 400", False),
    ("1.5 ton", "एसी 1.5TON 1 NOS 400", False),
    ("900mm", "१२ 900mm 2 PCS 400", True),
    ("900mm", "೧೨೩ 900mm 2 PCS 400", True),
    ("1.5 ton", "Split AC 1.5 ton 1 NOS 400", True),
    ("ಫ್ಯಾನ್ 900mm", "ಫ್ಯಾನ್ 900mm 2 PCS 400", True),
    ("900mm", "900mm 2 PCS 400", True),
])
def test_measurement_only_after_dropped_name(name, raw, readable):
    q = normalize_extracted_payload({"line_items": [
        {"description": name, "raw_text": raw, "amount": "400"},
    ]})
    row = q.line_items[0]
    assert row.readable is readable
    assert row.amount == D(400) and row.raw_text == raw


def test_fractional_asymmetric_cgst_sgst_rates_keep_duplicate_warning():
    # 9.001% vs 9.002% both money-round to 9.00, so exact Decimal rate comparison must keep the warning.
    q = Quote(
        line_items=[
            LineItem(id="1", description="Part 1", amount=D(100)),
            LineItem(id="2", description="Part 2", amount=D(200)),
        ],
        subtotal_stated=D(300),
        total_stated=D(354),
        tax_lines=[
            TaxLine(label="CGST", taxable_base=D(100), rate_percent=D("9.001"), amount=D("9.00")),
            TaxLine(label="SGST", taxable_base=D(100), rate_percent=D("9.002"), amount=D("9.00")),
            TaxLine(label="CGST", taxable_base=D(200), rate_percent=D(9), amount=D(18)),
            TaxLine(label="SGST", taxable_base=D(200), rate_percent=D(9), amount=D(18)),
        ],
    )
    findings, _ = audit_math(q)
    assert any(f.code == "POSSIBLE_DOUBLE_GST" for f in findings)


def test_asymmetric_itemized_cgst_sgst_keeps_duplicate_warning():
    q = Quote(
        line_items=[
            LineItem(id="1", description="Part 1", amount=D(100)),
            LineItem(id="2", description="Part 2", amount=D(200)),
        ],
        subtotal_stated=D(300),
        total_stated=D(372),
        tax_lines=[
            TaxLine(label="CGST", taxable_base=D(100), rate_percent=D(9), amount=D(9)),
            TaxLine(label="SGST", taxable_base=D(100), rate_percent=D(9), amount=D(9)),
            TaxLine(label="CGST", taxable_base=D(200), rate_percent=D(9), amount=D(18)),
            TaxLine(label="SGST", taxable_base=D(200), rate_percent=D(18), amount=D(36)),
        ],
    )
    findings, _ = audit_math(q)
    assert any(f.code == "POSSIBLE_DOUBLE_GST" for f in findings)


def test_symmetric_itemized_cgst_sgst_reconciles_cleanly():
    q = Quote(
        line_items=[
            LineItem(id="1", description="Part 1", amount=D(100)),
            LineItem(id="2", description="Part 2", amount=D(200)),
        ],
        subtotal_stated=D(300),
        total_stated=D(341),
        tax_lines=[
            TaxLine(label="CGST", taxable_base=D(100), rate_percent=D("2.5"), amount=D("2.50")),
            TaxLine(label="SGST", taxable_base=D(100), rate_percent=D("2.5"), amount=D("2.50")),
            TaxLine(label="CGST", taxable_base=D(200), rate_percent=D(9), amount=D(18)),
            TaxLine(label="SGST", taxable_base=D(200), rate_percent=D(9), amount=D(18)),
        ],
    )
    assert audit_math(q) == ([], "ok")


def test_non_tie_sub_paisa_is_not_treated_as_half_paisa_tie():
    # 18% of 0.37 = 0.0666 (above 0.065 -> strictly rounds to 0.07, so 0.06 is red).
    q_above = Quote(
        line_items=[LineItem(id="r1", description="Part", amount=D("0.37"))],
        tax_lines=[TaxLine(label="IGST", rate_percent=D(18), amount=D("0.06"))],
    )
    findings, status = audit_math(q_above)
    assert status == "issues"
    assert findings[0].code == "TAX_RATE_MISMATCH"


def schedule():
    return Quote(
        line_items=[LineItem(id=str(n), description=f"Part {n}", amount=n) for n in (100, 200, 300)],
        subtotal_stated=600, total_stated=669,
        tax_lines=[
            TaxLine(label="IGST", taxable_base=100, rate_percent=5, amount=5),
            TaxLine(label="IGST", taxable_base=200, rate_percent=5, amount=10),
            TaxLine(label="IGST", taxable_base=300, rate_percent=18, amount=54),
        ],
    )


def test_repeated_rate_with_distinct_complete_bases():
    assert audit_math(schedule()) == ([], "ok")


@pytest.mark.parametrize("case", ["repeat", "missing", "wrong", "inclusive", "overlap", "incomplete"])
def test_uncertain_schedules_keep_duplicate_warning(case):
    q = schedule()
    if case == "repeat":
        q.tax_lines[1] = q.tax_lines[0].model_copy()
        q.total_stated = D(664)
    elif case == "missing":
        q.tax_lines[0].taxable_base = None
    elif case == "wrong":
        q.tax_lines[0].amount = D(6)
        q.total_stated = D(670)
    elif case == "inclusive":
        q.line_items[0].description = "Part (incl. GST)"
    elif case == "overlap":
        q.tax_lines.append(TaxLine(label="GST", taxable_base=100, rate_percent=5, amount=5))
        q.total_stated = D(674)
    else:
        q.tax_lines.pop()
        q.total_stated = D(615)
    assert any(f.code == "POSSIBLE_DOUBLE_GST" for f in audit_math(q)[0])


@pytest.mark.parametrize("tax, status", [("0.04", "inconclusive"), ("0.05", "ok"),
                                         ("0.06", "issues"), ("0.03", "issues")])
def test_exact_half_paisa_tie_only(tax, status):
    q = Quote(line_items=[LineItem(id="r1", description="Part", amount=D("0.25"))],
              tax_lines=[TaxLine(label="IGST", rate_percent=18, amount=D(tax))])
    findings, actual = audit_math(q)
    assert actual == status
    if status == "inconclusive":
        assert findings[0].code == "TAX_INCONCLUSIVE"
        assert findings[0].delta == D("-0.01")
        assert audit_totals(q, findings, [])["math_discrepancy_total"] == 0
