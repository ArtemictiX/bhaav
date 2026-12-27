from decimal import Decimal

import pytest

from app.diff_engine import compare_quotes
from app.main import _run_audit_pipeline
from app.math_engine import audit_math, audit_totals
from app.schemas import Quote


def audit(q):
    findings, status = audit_math(q)
    return findings, status, audit_totals(q, findings, [])["math_discrepancy_total"]


def test_running_balance_never_becomes_disputed_amount():
    q = Quote(ocr_review="pending", total_stated="1000", line_items=[
        dict(id="i", description="Oil", amount="200")])
    result = _run_audit_pipeline(q, lang="en-IN", sample_id=None)
    assert result.math_status == "inconclusive"
    assert result.math_discrepancy_total is None
    assert "800" not in result.model_dump_json()
    assert all(f.severity == "amber" for f in result.math_findings)
    with pytest.raises(ValueError, match="all pages"):
        compare_quotes(q, q)
    assert audit(q.model_copy(update={"ocr_review": "amounts"}))[2] == Decimal("800")


@pytest.mark.parametrize("review", ["pending", "amounts", "verified", None])
def test_rate_basis_is_independent_of_page_confirmation(review):
    q = Quote(ocr_review=review, total_stated="90", line_items=[
        dict(id="i", description="Pack", amount="90", rate="10", quantity="10")])
    findings, status, discrepancy = audit(q)
    if review in {"pending", "amounts"}:
        assert status == "inconclusive"
        assert any(f.code == "RATE_BASIS_INCONCLUSIVE" and f.row_ids == ["i"] for f in findings)
        assert not discrepancy
    else:
        assert status == "issues" and discrepancy == Decimal("10")


def test_unreadable_rows_prevent_ocr_total_claim_even_after_confirmation():
    q = Quote(ocr_review="verified", subtotal_stated="40", total_stated="100",
              line_items=[dict(id="a", amount="40", readable=False)])
    findings, status, discrepancy = audit(q)
    assert status == "inconclusive" and not discrepancy
    assert not any(f.severity == "red" for f in findings)


def test_rounding_is_reviewable_and_bound_does_not_swallow_larger_errors():
    q = Quote(ocr_review="amounts", subtotal_stated="20.01", line_items=[
        dict(id="a", amount="10"), dict(id="b", amount="10")])
    assert audit(q)[0][0].code == "ROUNDING_INCONCLUSIVE"
    q.subtotal_stated = Decimal("20.02")
    assert audit(q)[2] == Decimal("0.02")


def test_distinct_tax_bases_do_not_assume_double_tax_on_an_unverified_page():
    q = Quote(ocr_review="pending", line_items=[dict(id="a", amount="100")],
              tax_lines=[dict(label="CGST", taxable_base=base, rate_percent="5", amount=amt)
                         for base, amt in [(100, 5), (200, 10)]])
    codes = {f.code for f in audit(q)[0]}
    assert "TAX_INCONCLUSIVE" in codes and "POSSIBLE_DOUBLE_GST" not in codes
    q.tax_lines[1].taxable_base = Decimal("100")
    assert "POSSIBLE_DOUBLE_GST" in {f.code for f in audit(q)[0]}


def test_rounding_envelope_is_capped_on_very_long_bills():
    items = [dict(id=f"r{i}", description=f"Item {i}", amount="10.00") for i in range(1, 121)]
    q = Quote(ocr_review="amounts", line_items=items, subtotal_stated="1200.50")
    findings, status, discrepancy = audit(q)
    assert status == "inconclusive" and discrepancy is None
    assert findings[0].code == "ROUNDING_INCONCLUSIVE"
    # ₹0.51 exceeds the ₹0.50 ceiling even on a 120-line bill and must stay a red mismatch.
    q_over = q.model_copy(update={"subtotal_stated": Decimal("1200.51")})
    findings_over, status_over, discrepancy_over = audit(q_over)
    assert status_over == "issues" and discrepancy_over == Decimal("0.51")
    assert any(f.code == "SUBTOTAL_MISMATCH" and f.severity == "red" for f in findings_over)


def test_statutory_gst_warning_persists_in_verdict_with_rate_or_rounding_review():
    q = Quote(
        ocr_review="amounts",
        vendor_type="garage",
        gstin_present=False,
        line_items=[
            dict(id="r1", description="Pack oil", quantity="10", rate="10", amount="90"),
            dict(id="r2", description="Filter", amount="10"),
        ],
        subtotal_stated="100.00",
        tax_lines=[dict(label="GST", rate_percent="18", amount="18.00")],
        total_stated="118.00",
    )
    res = _run_audit_pipeline(q, lang="en-IN", sample_id=None)
    assert res.math_status == "inconclusive"
    assert "pack rate" in res.verdict_en.lower()
    assert "GSTIN" in res.verdict_en
    assert "GSTIN" in res.verdict_hi
    assert any(p.id == "math:rate-basis" for p in res.whatsapp_composer.points)
    assert any("pack" in qs.text_en.lower() for qs in res.questions)


def test_rounding_and_source_inconclusive_produce_deterministic_reply_and_questions():
    q = Quote(
        ocr_review="amounts",
        line_items=[
            dict(id="a", description="Rice", amount="10.00"),
            dict(id="b", description="Dal", amount="10.00"),
        ],
        subtotal_stated="20.01",
    )
    res = _run_audit_pipeline(q, lang="en-IN", sample_id=None)
    assert any(p.id == "math:rounding" for p in res.whatsapp_composer.points)
    assert any("rounded" in qs.text_en.lower() for qs in res.questions)

    q_unreadable = Quote(
        ocr_review="amounts",
        line_items=[dict(id="a", description="Rice", amount="40.00", readable=False)],
        subtotal_stated="40.00",
        total_stated="100.00",
    )
    res_u = _run_audit_pipeline(q_unreadable, lang="en-IN", sample_id=None)
    assert any(p.id == "math:source" for p in res_u.whatsapp_composer.points)
    assert any("subtotal" in qs.text_en.lower() for qs in res_u.questions)


def test_service_note_budget_and_recorded_audio_block_unconfirmed_ocr():
    from app.diff_engine import budget_preview, prepare_service_note
    from app.sarvam.rehearse import speak_verdict
    from app.schemas import BudgetPreviewRequest, ServiceRequest

    pending_q = Quote(
        ocr_review="pending",
        line_items=[dict(id="r1", description="Oil", amount="500.00")],
        total_stated="500.00",
    )
    with pytest.raises(ValueError):
        budget_preview(BudgetPreviewRequest(quote=pending_q, target="400"))
    with pytest.raises(ValueError):
        prepare_service_note(ServiceRequest(quote=pending_q, extra_limit="0"))

    # Pending garage quote must never replay canonical recorded ₹400 audio.
    from app.config import get_settings
    canonical = Quote.model_validate_json((get_settings().samples_dir / "synthetic_garage" / "extract.json").read_bytes())
    pending_garage = canonical.model_copy(update={"ocr_review": "pending"})
    findings, status = audit_math(pending_garage)
    speech = speak_verdict(pending_garage, findings, status, [], lang="hi-IN")
    assert speech.source == "fixture" and speech.audio_base64 is None
    assert "पुष्टि नहीं हुई" in speech.script


@pytest.mark.parametrize("lang", ["en-IN", "hi-IN"])
def test_distinct_review_questions_fill_slots_after_repeated_rows(lang):
    from app.sarvam.questions import template_questions
    from app.schemas import MathFinding

    findings = [
        MathFinding(code=code + "_INCONCLUSIVE", severity="amber", message=code, row_ids=[str(i)])
        for i, code in enumerate(["RATE_BASIS"] * 4 + ["ROUNDING"] * 2 + ["SOURCE"])
    ]
    questions = template_questions(Quote(), findings, [], [], lang=lang)
    assert [q.row_id for q in questions] == ["0", None, None]
    assert len({q.text_local for q in questions}) == 3
    assert "pack" in questions[0].text_en
    assert "rounded" in questions[1].text_en
    assert "subtotal" in questions[2].text_en


def test_distinct_row_names_survive_dedup_and_limit():
    from app.sarvam.questions import template_questions
    from app.schemas import MathFinding

    rows = [dict(id=str(i), description=name) for i, name in
            enumerate(["Oil filter", "OIL  filter", "Oil seal", "Labour", "Brake pads"])]
    findings = [MathFinding(code="ROW_ARITHMETIC_MISMATCH", severity="red",
                            message="Rate", row_ids=[row["id"]]) for row in rows]
    questions = template_questions(Quote(line_items=rows), findings, [], [])
    assert [q.row_id for q in questions] == ["0", "2", "3"]


def test_document_ai_evidence_tables_match():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    rows = [next(line for line in (root / name).read_text(encoding="utf-8").splitlines()
                 if line.startswith("| Document AI | Extract |")) for name in ("README.md", "STAGING.md")]
    assert rows[0] == rows[1]
    assert "12 masked real retail/kaccha tables (`basic`)" in rows[0]
