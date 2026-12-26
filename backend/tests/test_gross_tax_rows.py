from decimal import Decimal

import pytest

from app.math_engine import audit_math, audit_totals, build_verdict_text
from app.schemas import Quote
from scripts.benchmark import Reading


def receipt():
    return Quote(
        line_items=[
            dict(id=str(i), quantity=1, rate=net, amount=gross, description=f"Item {i}")
            for i, (net, gross) in enumerate([
                (400, 448), (100, 105), (100, 103), (150, 150), (50, 50), (100, 112)
            ])
        ],
        subtotal_stated=900, total_stated=968,
        tax_lines=[dict(label="IGST", rate_percent=r, amount=a)
                   for r, a in [(0, 0), (3, 3), (5, 5), (12, 60)]],
    )


def test_each_slab_reconciles_without_claiming_savings():
    q = receipt()
    findings, status = audit_math(q)
    assert status == "inconclusive"
    assert not any(f.severity == "red" for f in findings)
    assert "GROSS_ROWS_INCONCLUSIVE" in {f.code for f in findings}
    assert "GROSS_ROWS_INCONCLUSIVE" in Reading.from_quote(q).flags
    assert not audit_totals(q, findings, [])["math_discrepancy_total"]
    assert "include GST" in build_verdict_text(q, findings, status, [])
    assert "जीएसटी" in build_verdict_text(q, findings, status, [], lang="hi-IN")


def test_tax_inclusive_rows_allow_only_correct_whole_rupee_rounding():
    q = Quote(line_items=[
        dict(id="a", quantity=1, rate=2535, amount="2991.30"),
        dict(id="b", quantity=1, rate=1270, amount="1498.60"),
    ], subtotal_stated=3805, total_stated=4490,
        tax_lines=[dict(label="IGST", taxable_base=3805, rate_percent=18, amount="684.90")])
    assert audit_math(q)[1] == "inconclusive"
    q.total_stated = Decimal("4489.91")
    assert "TOTAL_MISMATCH" in {f.code for f in audit_math(q)[0]}


@pytest.mark.parametrize("change", ["offset", "slab", "base", "total", "missing", "credit"])
def test_matching_summary_alone_cannot_explain_rows(change):
    q = receipt()
    if change == "offset":
        q.line_items[0].amount += Decimal(1)
        q.line_items[1].amount -= Decimal(1)
    elif change == "slab":
        q.tax_lines[1].amount += Decimal(1)
        q.tax_lines[2].amount -= Decimal(1)
    elif change == "base":
        q.tax_lines[3].taxable_base = Decimal(450)
    elif change == "total":
        q.total_stated += Decimal(1)
    elif change == "missing":
        q.line_items[1].readable = False
    else:
        q.discount = Decimal(1)
    findings, status = audit_math(q)
    assert status == "issues"
    assert any(f.code == "ROW_ARITHMETIC_MISMATCH" for f in findings)
    assert all(f.code != "GROSS_ROWS_INCONCLUSIVE" for f in findings)


@pytest.mark.parametrize("base", [None, "67849.07"])
def test_gross_mrp_and_net_tax_summary(base):
    q = Quote(
        line_items=[dict(id=str(i), quantity=n, rate=p, amount=a)
                    for i, (n, p, a) in enumerate([(2, 25000, 50000), (1, 28000, 28000), (1, 500, 500)])],
        subtotal_stated="67849.07", total_stated=78500,
        tax_lines=[dict(label=t, taxable_base=base, amount=a)
                   for t, a in [("CGST", None), ("SGST", None), ("IGST", "10650.93")]],
    )
    findings, status = audit_math(q)
    assert status == "inconclusive"
    assert {f.code for f in findings} == {"TAX_INCONCLUSIVE", "GROSS_ROWS_INCONCLUSIVE"}
    assert not audit_totals(q, findings, [])["math_discrepancy_total"]
    q.tax_lines[-1].amount += Decimal("0.01")
    assert "SUBTOTAL_MISMATCH" in {f.code for f in audit_math(q)[0]}
    q.tax_lines[-1].amount -= Decimal("0.01")
    q.line_items[0].amount += Decimal(1)
    q.line_items[1].amount -= Decimal(1)
    assert sum(f.code == "ROW_ARITHMETIC_MISMATCH" for f in audit_math(q)[0]) == 2


def test_genuine_double_gst_and_split_tax_errors_remain_detectable():
    # Genuine double GST: line explicitly says "(incl. GST)" and separate GST is added on top of total
    double_gst = Quote(
        line_items=[
            dict(id="1", description="AC service (incl. GST)", quantity=1, rate=2000, amount=2000),
        ],
        subtotal_stated=2000,
        tax_lines=[dict(label="GST", rate_percent=18, amount=360)],
        total_stated=2360,
    )
    findings, status = audit_math(double_gst)
    codes = {f.code for f in findings}
    assert "POSSIBLE_DOUBLE_GST" in codes
    assert "GROSS_ROWS_INCONCLUSIVE" not in codes
    assert status == "issues"

    # Genuine CGST+SGST rate error still flagged red
    bad_split = Quote(
        line_items=[dict(id="1", description="Spare part", quantity=1, rate=1000, amount=1000)],
        subtotal_stated=1000,
        tax_lines=[
            dict(label="CGST", taxable_base=1000, rate_percent=9, amount=90),
            dict(label="SGST", taxable_base=1000, rate_percent=9, amount=110),
        ],
        total_stated=1200,
    )
    split_findings, split_status = audit_math(bad_split)
    assert split_status == "issues"
    assert any(f.code == "TAX_RATE_MISMATCH" and f.severity == "red" for f in split_findings)


def test_gross_rows_inconclusive_generates_polite_whatsapp_confirmation():
    from app.whatsapp import build_whatsapp_composer

    q = receipt()
    findings, _ = audit_math(q)
    composer = build_whatsapp_composer(q, findings, [], [], [])
    point_ids = [p.id for p in composer.points]
    assert "math:GROSS_ROWS_INCONCLUSIVE" in point_ids
    drafts = composer.drafts()
    assert "already include GST" in drafts["en"]
    assert "GST" in drafts["hi"]
    assert "already included" in drafts["hinglish"]
