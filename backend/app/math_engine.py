from __future__ import annotations

import re
import string
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.numbers import quantize_inr as _q
from app.schemas import MathFinding, MathStatus, Quote, RowFlag, RuleFinding


def _mismatch(expected: Decimal, actual: Decimal) -> bool:
    # Allow only a displayed whole-rupee rounding of the exact amount.
    rounded = expected.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return actual != expected and actual != rounded


def _norm_desc(text: str) -> str:
    cleaned = "".join(" " if c in string.punctuation else c for c in text.casefold())
    return re.sub(r"\s+", " ", cleaned).strip()


def _has_inclusive_gst(text: str) -> bool:
    t = (text or "").lower()
    return ("gst" in t) and ("incl" in t or "inclusive" in t)


def _format_row_numbers(nums: list[int]) -> str:
    if not nums:
        return ""
    if len(nums) == 1:
        return str(nums[0])
    if len(nums) == 2:
        return f"{nums[0]} and {nums[1]}"
    return ", ".join(str(n) for n in nums[:-1]) + f", and {nums[-1]}"


def audit_math(quote: Quote) -> tuple[list[MathFinding], MathStatus]:
    """Deterministic arithmetic audit of a Quote. Zero LLM involvement."""
    findings: list[MathFinding] = []
    has_red = False
    row_num_map = {item.id: idx for idx, item in enumerate(quote.line_items, start=1)}
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    missing = [i.id for i in items if not i.readable or i.amount is None]
    missing_nums = [row_num_map[rid] for rid in missing if rid in row_num_map]
    has_unreadable = bool(missing) or not items
    missing_tax = any(t.amount is None for t in quote.tax_lines)
    if has_unreadable and quote.subtotal_stated is None:
        row_ref = (
            f"Row {_format_row_numbers(missing_nums)} is"
            if len(missing_nums) == 1
            else f"Rows {_format_row_numbers(missing_nums)} are"
        )
        msg = (
            f"{row_ref} unreadable or missing an amount. Enter missing amounts before verifying the bill."
            if missing_nums
            else "Enter missing item amounts before verifying the bill."
        )
        findings.append(MathFinding(
            code="ITEMS_INCONCLUSIVE", severity="amber", row_ids=missing,
            message=msg,
        ))

    # 1. Per-row qty * rate == amount
    for idx, item in enumerate(quote.line_items, start=1):
        if not item.readable:
            continue
        if item.quantity is not None and item.rate is not None and item.amount is not None:
            expected = _q(item.quantity * item.rate)
            actual = _q(item.amount)
            delta = _q(actual - expected)
            if _mismatch(expected, actual):
                has_red = True
                findings.append(
                    MathFinding(
                        code="ROW_ARITHMETIC_MISMATCH",
                        severity="red",
                        row_ids=[item.id],
                        expected=expected,
                        actual=actual,
                        delta=delta,
                        message=(
                            f"Row {idx} ('{item.description}'): "
                            f"{_q(item.quantity)} × ₹{_q(item.rate)} = ₹{expected}, "
                            f"but amount is ₹{actual} (off by ₹{delta})."
                        ),
                    )
                )

    # 2. Duplicate rows (same normalized description + same amount)
    seen: dict[tuple[str, Decimal], list[str]] = defaultdict(list)
    for item in quote.line_items:
        if not item.readable or item.amount is None:
            continue
        norm = _norm_desc(item.description)
        if not norm:
            continue
        seen[(norm, _q(item.amount))].append(item.id)
    for (norm, amt), ids in seen.items():
        if len(ids) > 1:
            nums = [row_num_map[rid] for rid in ids if rid in row_num_map]
            row_label = f"Rows {_format_row_numbers(nums)}" if nums else "Multiple rows"
            findings.append(
                MathFinding(
                    code="DUPLICATE_ROW",
                    severity="amber",
                    row_ids=ids,
                    expected=amt,
                    actual=_q(amt * len(ids)),
                    delta=_q(amt * (len(ids) - 1)),
                    message=(
                        f"{row_label} repeat '{norm}' at ₹{amt} each "
                        f"(possible duplicate billing of ₹{_q(amt * (len(ids) - 1))})."
                    ),
                )
            )

    # 3. Subtotal check (sum of readable non-tax, non-discount amounts)
    item_amounts: list[Decimal] = []
    for item in quote.line_items:
        if not item.readable or item.item_type in {"tax", "discount"}:
            continue
        if item.amount is not None:
            item_amounts.append(_q(item.amount))

    computed_subtotal = _q(sum(item_amounts, Decimal("0.00")))

    if quote.subtotal_stated is not None:
        stated_sub = _q(quote.subtotal_stated)
        if has_unreadable:
            row_ref = (
                f"Row {_format_row_numbers(missing_nums)} is unreadable or missing an amount"
                if len(missing_nums) == 1
                else f"Rows {_format_row_numbers(missing_nums)} are unreadable or missing amounts"
            )
            findings.append(
                MathFinding(
                    code="SUBTOTAL_INCONCLUSIVE",
                    severity="amber",
                    row_ids=missing,
                    expected=computed_subtotal,
                    actual=stated_sub,
                    delta=_q(stated_sub - computed_subtotal),
                    message=(
                        f"Cannot verify stated subtotal ₹{stated_sub} yet because "
                        f"{row_ref if missing_nums else 'item amounts are missing'}. "
                        f"Readable items sum to ₹{computed_subtotal}."
                    ),
                )
            )
        else:
            delta = _q(stated_sub - computed_subtotal)
            if _mismatch(computed_subtotal, stated_sub):
                has_red = True
                findings.append(
                    MathFinding(
                        code="SUBTOTAL_MISMATCH",
                        severity="red",
                        row_ids=[],
                        expected=computed_subtotal,
                        actual=stated_sub,
                        delta=delta,
                        message=(
                            f"Readable line items sum to ₹{computed_subtotal}, "
                            f"but stated subtotal is ₹{stated_sub} (difference of ₹{delta})."
                        ),
                    )
                )

    # 4. Tax checks: rate mismatch + possible double GST
    tax_total = Decimal("0.00")
    base_for_tax = _q(quote.subtotal_stated) if quote.subtotal_stated is not None else computed_subtotal
    discount = _q(quote.discount) if quote.discount is not None else Decimal("0.00")
    taxable_base = _q(max(Decimal("0.00"), base_for_tax - discount))

    inclusive_rows = [
        i.id for i in quote.line_items
        if i.readable and (_has_inclusive_gst(i.description) or _has_inclusive_gst(i.raw_text or ""))
    ]
    rates = {t.rate_percent for t in quote.tax_lines}
    unknown_base = bool(inclusive_rows) or len(rates) > 1 or (has_unreadable and quote.subtotal_stated is None)
    tax_incomplete = missing_tax or any(
        t.rate_percent is None or (unknown_base and t.taxable_base is None)
        for t in quote.tax_lines
    )
    if tax_incomplete:
        findings.append(MathFinding(
            code="TAX_INCONCLUSIVE", severity="amber",
            message="Cannot verify all taxes. Confirm each tax rate, amount and taxable base.",
        ))

    seen_taxes: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, tax in enumerate(quote.tax_lines):
        if tax.amount is not None:
            tax_total = _q(tax_total + _q(tax.amount))
        norm_label = _norm_desc(tax.label)
        rate_key = str(_q(tax.rate_percent)) if tax.rate_percent is not None else ""
        seen_taxes[(norm_label, rate_key)].append(idx)

        if tax.taxable_base is None and unknown_base:
            continue
        line_base = taxable_base if tax.taxable_base is None else _q(tax.taxable_base)
        if tax.rate_percent is not None and tax.amount is not None and line_base >= 0:
            expected_tax = _q(line_base * tax.rate_percent / Decimal("100"))
            actual_tax = _q(tax.amount)
            delta = _q(actual_tax - expected_tax)
            if _mismatch(expected_tax, actual_tax):
                has_red = True
                findings.append(
                    MathFinding(
                        code="TAX_RATE_MISMATCH",
                        tax_index=idx,
                        severity="red",
                        row_ids=[],
                        expected=expected_tax,
                        actual=actual_tax,
                        delta=delta,
                        message=(
                            f"Tax '{tax.label}' at {_q(tax.rate_percent)}% of ₹{line_base} "
                            f"should be ₹{expected_tax}, but bill shows ₹{actual_tax} (off by ₹{delta})."
                        ),
                    )
                )

    double_gst_flagged = False
    for (norm_label, rate_key), idxs in seen_taxes.items():
        if len(idxs) > 1:
            double_gst_flagged = True
            findings.append(
                MathFinding(
                    code="POSSIBLE_DOUBLE_GST",
                    severity="amber",
                    row_ids=[],
                    expected=None,
                    actual=None,
                    delta=None,
                    message=(
                        f"Tax line '{norm_label}'"
                        + (f" ({rate_key}%)" if rate_key else "")
                        + f" appears {len(idxs)} times — check for duplicate tax billing."
                    ),
                )
            )

    if inclusive_rows and quote.tax_lines and not double_gst_flagged:
        row_names = {i.id: (i.description.strip() or "an item") for i in quote.line_items}
        labels = ", ".join(f"‘{row_names.get(rid, rid)}’" for rid in inclusive_rows)
        findings.append(
            MathFinding(
                code="POSSIBLE_DOUBLE_GST",
                severity="amber",
                row_ids=inclusive_rows,
                expected=None,
                actual=None,
                delta=None,
                message=(
                    f"{labels} already state GST is included, "
                    f"while the quote also adds separate tax line(s). Confirm GST isn't charged twice."
                ),
            )
        )

    # 5. Grand total check
    if quote.total_stated is not None and not missing_tax:
        stated_total = _q(quote.total_stated)
        expected_total = _q(base_for_tax + tax_total - discount)
        delta = _q(stated_total - expected_total)
        if _mismatch(expected_total, stated_total):
            if has_unreadable and quote.subtotal_stated is None:
                findings.append(
                    MathFinding(
                        code="TOTAL_INCONCLUSIVE",
                        severity="amber",
                        row_ids=[i.id for i in quote.line_items if not i.readable],
                        expected=expected_total,
                        actual=stated_total,
                        delta=delta,
                        message=(
                            f"Cannot fully verify stated total ₹{stated_total} because at least one row "
                            f"could not be read. Readable subtotal + taxes − discount = ₹{expected_total}."
                        ),
                    )
                )
            else:
                has_red = True
                findings.append(
                    MathFinding(
                        code="TOTAL_MISMATCH",
                        severity="red",
                        row_ids=[],
                        expected=expected_total,
                        actual=stated_total,
                        delta=delta,
                        message=(
                            f"Subtotal ₹{base_for_tax} + taxes ₹{tax_total} − discount ₹{discount} "
                            f"= ₹{expected_total}, but stated total is ₹{stated_total} (off by ₹{delta})."
                        ),
                    )
                )

    if has_red:
        status: MathStatus = "issues"
    elif has_unreadable or (tax_incomplete and not any(f.code == "POSSIBLE_DOUBLE_GST" for f in findings)):
        status = "inconclusive"
    elif any(f.severity == "amber" for f in findings):
        status = "issues"
    else:
        checked = quote.subtotal_stated is not None or quote.total_stated is not None or any(
            i.quantity is not None and i.rate is not None for i in items
        ) or bool(quote.tax_lines)
        status = "ok" if checked else "inconclusive"

    return findings, status


def _fmt_rupee(val: Decimal | None) -> str:
    if val is None:
        return ""
    q = _q(val)
    if q == q.to_integral_value():
        return f"₹{int(q)}"
    return f"₹{q}"


def subtotal_conflicts_with_matching_total(quote: Quote, findings: list[MathFinding]) -> bool:
    """True when SUBTOTAL_MISMATCH + TOTAL_MISMATCH both fire because subtotal_stated is wrong
    while the final total_stated actually agrees with items + taxes - discount."""
    red_codes = {f.code for f in findings if f.severity == "red"}
    if not {"SUBTOTAL_MISMATCH", "TOTAL_MISMATCH"}.issubset(red_codes):
        return False
    if quote.subtotal_stated is None or quote.total_stated is None:
        return False
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    if not items or any(not i.readable or i.amount is None for i in items):
        return False
    if any(t.amount is None for t in quote.tax_lines):
        return False
    items_sum = _q(sum((_q(i.amount) for i in items if i.amount is not None), Decimal("0.00")))
    tax_sum = _q(sum((_q(t.amount) for t in quote.tax_lines if t.amount is not None), Decimal("0.00")))
    discount = _q(quote.discount) if quote.discount is not None else Decimal("0.00")
    direct_total = _q(items_sum + tax_sum - discount)
    return not _mismatch(direct_total, _q(quote.total_stated))


def audit_totals(quote: Quote, findings: list[MathFinding], flags: list[RowFlag]) -> dict[str, Any]:
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    item_sum = None
    if items and all(i.readable and i.amount is not None for i in items):
        item_sum = sum((_q(i.amount) for i in items if i.amount is not None), Decimal("0.00"))
    # Magnitudes of failed checks, not a prediction of savings.
    # Withhold a combined rupee total when multiple dependent stages conflict (e.g. subtotal + total).
    red_with_delta = [f for f in findings if f.severity == "red" and f.delta is not None]
    red_codes = {f.code for f in red_with_delta}
    if not red_with_delta:
        math_discrepancy_total: Decimal | None = Decimal("0.00")
        math_discrepancy_conflict = False
    elif len(red_with_delta) == 1 or red_codes == {"ROW_ARITHMETIC_MISMATCH"}:
        math_discrepancy_total = sum((abs(f.delta) for f in red_with_delta if f.delta is not None), Decimal("0.00"))
        math_discrepancy_conflict = False
    else:
        math_discrepancy_total = None
        # Separate rates can each be wrong while the printed sums agree.
        # Keep their individual deltas without promising a combined correction.
        math_discrepancy_conflict = bool(red_codes & {"SUBTOTAL_MISMATCH", "TOTAL_MISMATCH"})

    flagged = {f.row_id for f in flags if f.label not in {"clear", "abstain", "unreadable", "math_mismatch"}}
    return {
        "item_sum": item_sum,
        "math_discrepancy_total": math_discrepancy_total,
        "math_discrepancy_conflict": math_discrepancy_conflict,
        "clarify_exposure_total": sum(
            (_q(i.amount) for i in quote.line_items if i.readable and i.id in flagged and i.amount is not None),
            Decimal("0.00"),
        ),
    }


def build_verdict_text(
    quote: Quote,
    math_findings: list[MathFinding],
    math_status: MathStatus,
    rule_findings: list[RuleFinding],
    *,
    lang: Literal["hi-IN", "en-IN"] = "en-IN",
) -> str:
    """Single deterministic verdict sentence shared by UI Verdict Strip and spoken TTS."""
    totals = audit_totals(quote, math_findings, [])
    red_total: Decimal | None = totals["math_discrepancy_total"]
    separate_checks = red_total is None
    subtotal_conflict = subtotal_conflicts_with_matching_total(quote, math_findings)
    red_count = sum(1 for f in math_findings if f.severity == "red")
    has_amber_math = any(f.severity == "amber" for f in math_findings)
    unreadable_count = sum(
        1 for i in quote.line_items
        if i.item_type not in {"tax", "discount"} and (not i.readable or i.amount is None)
    )
    has_incomplete = unreadable_count > 0 or any(f.code.endswith("_INCONCLUSIVE") for f in math_findings)

    sub_finding = next((f for f in math_findings if f.code == "SUBTOTAL_MISMATCH"), None)
    total_str = _fmt_rupee(quote.total_stated) if quote.total_stated is not None else ""

    has_gstin_issue = any(r.code in {"GST_WITHOUT_GSTIN", "INVALID_GSTIN"} for r in rule_findings)
    has_comp_issue = any(r.code == "COMPOSITION_DEALER_GST" for r in rule_findings)
    has_28_issue = any(r.code == "AUTO_PARTS_GST_28_POST_SEPT2025" for r in rule_findings)

    if lang == "hi-IN":
        doc_label = "जमा राशि हिसाब" if quote.vendor_type == "landlord" else "एस्टीमेट"
        prefix = f"इस {total_str} के {doc_label} में " if total_str else f"इस {doc_label} में "
        parts: list[str] = []
        if math_status == "inconclusive":
            parts.append("कुछ लाइनें अधूरी हैं, इसलिए कुल जोड़ की पुष्टि नहीं हो सकी।")
        elif subtotal_conflict and sub_finding is not None:
            parts.append(
                f"लिखा सबटोटल ({_fmt_rupee(sub_finding.actual)}) आइटम्स के जोड़ ({_fmt_rupee(sub_finding.expected)}) "
                f"और कुल रकम ({total_str}) दोनों से मेल नहीं खाता।"
            )
        elif separate_checks:
            parts.append(f"{red_count} जाँचें विफल हुईं। हर चिह्नित जाँच अलग से देखें।")
        elif red_total is not None and red_total > 0:
            parts.append(f"गणना में {_fmt_rupee(red_total)} का अंतर मिला है।")
            if unreadable_count > 0:
                parts.append(f"{unreadable_count} अपठनीय लाइन अधूरी है, इसलिए सबटोटल की पूरी पुष्टि बाकी है।")
            elif has_incomplete:
                parts.append("कुछ अन्य लाइनें अधूरी हैं।")
        elif has_amber_math:
            parts.append("चिह्नित बिलिंग जाँच देख लें।")
        else:
            parts.append("कुल जोड़ सही मिलता है।")

        if has_comp_issue:
            parts.append("कम्पोज़िशन डीलर GST नहीं वसूल सकता।")
        elif has_gstin_issue:
            parts.append("बिना वैध GSTIN के GST लगा है।")
        elif has_28_issue:
            parts.append("ऑटो पार्ट्स पर 28 प्रतिशत GST की जगह 18 प्रतिशत स्लैब जाँच लें।")

        if subtotal_conflict:
            parts.append("भुगतान से पहले सही सबटोटल की पुष्टि कर लें।")
        elif red_count:
            parts.append("आगे बढ़ने से पहले आइटमाइज्ड ब्रेकअप और सही बिल मांग लें।")
        return (prefix + " ".join(parts))[:320]

    doc_label = "deposit settlement" if quote.vendor_type == "landlord" else "estimate"
    prefix = f"On this {total_str} {doc_label}, " if total_str else f"On this {doc_label}, "
    parts = []
    if math_status == "inconclusive":
        parts.append("some rows are incomplete so totals cannot be verified yet.")
    elif subtotal_conflict and sub_finding is not None:
        parts.append(
            f"the printed subtotal ({_fmt_rupee(sub_finding.actual)}) conflicts with both the items "
            f"({_fmt_rupee(sub_finding.expected)}) and the final total ({total_str})."
        )
    elif separate_checks:
        parts.append(
            f"{red_count} checks failed. Review each check separately before paying."
        )
    elif red_total is not None and red_total > 0:
        parts.append(f"we found a {_fmt_rupee(red_total)} arithmetic discrepancy.")
        if unreadable_count > 0:
            row_word = "row is" if unreadable_count == 1 else "rows are"
            parts.append(f"{unreadable_count} unreadable {row_word} still incomplete, so totals remain unverified.")
        elif has_incomplete:
            parts.append("Some other rows are still incomplete.")
    elif has_amber_math:
        parts.append("review the highlighted billing checks before confirming.")
    else:
        parts.append("the listed arithmetic reconciles cleanly.")

    if has_comp_issue:
        parts.append("A composition dealer cannot charge GST.")
    elif has_gstin_issue:
        parts.append("GST is billed without a verified GSTIN.")
    elif has_28_issue:
        parts.append("Check why 28% GST is billed instead of the 18% auto-parts slab.")

    if subtotal_conflict:
        parts.append("Confirm the right subtotal before paying.")
    elif red_count:
        parts.append("Ask for an itemized breakup and corrected bill before confirming.")
    return (prefix + " ".join(parts))[:320]
