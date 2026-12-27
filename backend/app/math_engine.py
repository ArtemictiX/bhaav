from __future__ import annotations

import re
import string
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from app.numbers import quantize_inr as _q
from app.schemas import LineItem, MathFinding, MathStatus, Quote, RowFlag, RuleFinding, TaxLine


def is_ambiguous_negative_item(item: LineItem) -> bool:
    """True when a non-discount charge carries a negative figure, or a discount row has negative qty."""
    if item.item_type == "discount":
        return item.quantity is not None and item.quantity < 0
    return any(v is not None and v < 0 for v in (item.amount, item.rate, item.quantity))


def is_ambiguous_negative_tax(tax: TaxLine) -> bool:
    """True when a tax line has a negative amount, rate, or taxable base."""
    return any(v is not None and v < 0 for v in (tax.amount, tax.rate_percent, tax.taxable_base))


def resolve_quote_discount(quote: Quote) -> tuple[Decimal | None, Decimal, bool, bool]:
    """Resolve effective discount magnitude without double-deducting row vs summary discounts.

    Returns (effective_discount, row_discount_total, has_conflict, has_unreadable_discount).
    """
    zero = Decimal("0.00")
    discount_rows = [i for i in quote.line_items if i.item_type == "discount"]
    if any(not i.readable or i.amount is None or is_ambiguous_negative_item(i) for i in discount_rows):
        return None, zero, False, True

    row_discount = _q(sum((abs(_q(i.amount)) for i in discount_rows if i.amount is not None), zero))
    header_discount = abs(_q(quote.discount)) if quote.discount is not None else zero

    if row_discount > 0 and header_discount > 0:
        if _mismatch(row_discount, header_discount):
            return None, row_discount, True, False
        # Identical line-item and summary discount values: count once to avoid double deduction.
        return row_discount, row_discount, False, False

    effective = row_discount if row_discount > 0 else header_discount
    return effective, row_discount, False, False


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


def _gross_row_evidence(quote: Quote) -> bool:
    """Prove a possible net-price/gross-amount layout using each printed GST slab."""
    if not quote.tax_lines or not quote.subtotal_stated or not quote.total_stated or quote.discount:
        return False
    slabs: dict[Decimal, TaxLine] = {}
    for tax in quote.tax_lines:
        rate = tax.rate_percent
        if (rate is None or rate in slabs or tax.amount is None or is_ambiguous_negative_tax(tax)
                or not re.search(r"\bI?GST\b", tax.label, re.I)):
            return False
        slabs[rate] = tax
    bases: dict[Decimal, Decimal] = defaultdict(Decimal)
    increments: dict[Decimal, Decimal] = defaultdict(Decimal)
    net_sum = gross_sum = Decimal(0)
    for row in quote.line_items:
        if (not row.readable or row.item_type in {"tax", "discount"} or row.quantity is None
                or row.rate is None or row.amount is None or is_ambiguous_negative_item(row)):
            return False
        net = _q(row.quantity * row.rate)
        gross = _q(row.amount)
        net_sum += net
        gross_sum += gross
        if gross == net:
            continue
        matches = [r for r in slabs if r > 0 and _q(net * r / 100) == gross - net]
        if len(matches) != 1:
            return False
        bases[matches[0]] += net
        increments[matches[0]] += gross - net
    return (gross_sum > net_sum and net_sum == quote.subtotal_stated
            and not _mismatch(gross_sum, quote.total_stated)
            and all(increments[r] == tax.amount and
                    (not r or tax.taxable_base is None or tax.taxable_base == bases[r])
                    for r, tax in slabs.items()))


def _inclusive_unit_prices(quote: Quote) -> bool:
    """An exact gross extension on every row can coexist with a separate net subtotal."""
    subtotal, total = quote.subtotal_stated, quote.total_stated
    if not subtotal or not total or not 0 < subtotal < total or quote.discount:
        return False
    tax_sum = Decimal(0)
    for tax in quote.tax_lines:
        if is_ambiguous_negative_tax(tax) or not re.search(r"\b[ICS]?GST\b", tax.label, re.I):
            return False
        if tax.amount is None:
            # A blank CGST/SGST column is common on IGST invoices.
            if tax.rate_percent or tax.taxable_base not in (None, subtotal):
                return False
            continue
        if tax.taxable_base is not None and tax.taxable_base > subtotal:
            return False
        tax_sum += tax.amount
    if subtotal + tax_sum != total:
        return False
    gross = Decimal(0)
    for row in quote.line_items:
        if (not row.readable or row.item_type in {"tax", "discount"}
                or not row.quantity or row.rate is None or row.amount is None
                or is_ambiguous_negative_item(row) or _q(row.quantity * row.rate) != row.amount):
            return False
        gross += row.amount
    return gross == total


def _itemized_gst_labels(quote: Quote, amounts: list[Decimal], tax_total: Decimal) -> set[str]:
    """Recognize complete per-item schedules without guessing which rows are taxed."""
    if len(amounts) < 2 or len(amounts) != len(quote.line_items) or min(amounts) <= 0:
        return set()
    bases = set(amounts)
    subtotal = sum(amounts, Decimal(0))
    if (
        len(bases) != len(amounts) or quote.discount
        or quote.subtotal_stated != subtotal or quote.total_stated is None
        or _mismatch(subtotal + tax_total, quote.total_stated)
    ):
        return set()
    covered: dict[str, set[Decimal]] = defaultdict(set)
    rates_by_key: dict[tuple[str, Decimal], Decimal] = {}
    for tax in quote.tax_lines:
        label = _norm_desc(tax.label)
        base = tax.taxable_base
        if (base is None or base not in bases or base in covered[label]
                or tax.rate_percent is None or tax.rate_percent <= 0
                or tax.amount != _q(base * tax.rate_percent / Decimal(100))):
            return set()
        covered[label].add(base)
        rates_by_key[(label, base)] = tax.rate_percent
    labels = set(covered)
    if labels not in ({"igst"}, {"gst"}, {"cgst", "sgst"}):
        return set()
    if not all(group == bases for group in covered.values()):
        return set()
    if labels == {"cgst", "sgst"} and any(
        rates_by_key[("cgst", b)] != rates_by_key[("sgst", b)] for b in bases
    ):
        return set()
    return labels


def audit_math(quote: Quote) -> tuple[list[MathFinding], MathStatus]:
    """Deterministic arithmetic audit of a Quote. Zero LLM involvement."""
    findings: list[MathFinding] = []
    has_red = False
    row_num_map = {item.id: idx for idx, item in enumerate(quote.line_items, start=1)}
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    ambiguous_neg_ids: set[str] = set()
    for idx, item in enumerate(quote.line_items, start=1):
        if is_ambiguous_negative_item(item):
            ambiguous_neg_ids.add(item.id)
            signed_amt = _q(item.amount) if item.amount is not None else None
            amt_detail = f" (₹{signed_amt})" if signed_amt is not None else ""
            findings.append(
                MathFinding(
                    code="NEGATIVE_AMOUNT_REVIEW",
                    severity="amber",
                    row_ids=[item.id],
                    actual=signed_amt,
                    message=(
                        f"Row {idx} ('{item.description or 'unnamed'}') has a negative value{amt_detail}. "
                        "Confirm on the bill whether it is a credit/discount, a struck-out line, or a misread positive charge."
                    ),
                )
            )

    negative_tax_idxs: set[int] = set()
    for idx, tax in enumerate(quote.tax_lines):
        if is_ambiguous_negative_tax(tax):
            negative_tax_idxs.add(idx)
            signed_tax = _q(tax.amount) if tax.amount is not None else None
            findings.append(
                MathFinding(
                    code="NEGATIVE_AMOUNT_REVIEW",
                    tax_index=idx,
                    severity="amber",
                    actual=signed_tax,
                    message=(
                        f"Tax '{tax.label}' has a negative value. "
                        "Confirm on the bill before relying on tax or total checks."
                    ),
                )
            )

    negative_stated_subtotal = quote.subtotal_stated is not None and quote.subtotal_stated < 0
    if negative_stated_subtotal:
        findings.append(
            MathFinding(
                code="NEGATIVE_AMOUNT_REVIEW",
                severity="amber",
                actual=_q(quote.subtotal_stated),
                message=(
                    f"Stated subtotal is negative (₹{_q(quote.subtotal_stated)}). "
                    "Confirm the printed subtotal on the bill before relying on totals."
                ),
            )
        )
    negative_stated_total = quote.total_stated is not None and quote.total_stated < 0
    if negative_stated_total:
        findings.append(
            MathFinding(
                code="NEGATIVE_AMOUNT_REVIEW",
                severity="amber",
                actual=_q(quote.total_stated),
                message=(
                    f"Stated total is negative (₹{_q(quote.total_stated)}). "
                    "Confirm the printed grand total on the bill before relying on totals."
                ),
            )
        )

    effective_discount, row_discount_total, discount_conflict, discount_unreadable = resolve_quote_discount(quote)
    if discount_conflict:
        findings.append(
            MathFinding(
                code="DISCOUNT_CONFLICT",
                severity="amber",
                expected=row_discount_total,
                actual=abs(_q(quote.discount)) if quote.discount is not None else None,
                message=(
                    f"Discount line items total ₹{row_discount_total}, while the summary discount is "
                    f"₹{abs(_q(quote.discount)) if quote.discount is not None else Decimal('0.00')}. "
                    "Confirm which discount applies so it is not deducted twice."
                ),
            )
        )
    elif discount_unreadable:
        bad_disc_ids = [
            i.id for i in quote.line_items
            if i.item_type == "discount" and (not i.readable or i.amount is None or is_ambiguous_negative_item(i))
        ]
        findings.append(
            MathFinding(
                code="DISCOUNT_INCONCLUSIVE",
                severity="amber",
                row_ids=bad_disc_ids,
                message="A discount or credit row is incomplete or needs confirmation before verifying totals.",
            )
        )

    missing = [i.id for i in items if not i.readable or i.amount is None or i.id in ambiguous_neg_ids]
    missing_nums = [row_num_map[rid] for rid in missing if rid in row_num_map]
    has_unreadable = bool(missing) or not items
    missing_tax = any(t.amount is None for t in quote.tax_lines) or bool(negative_tax_idxs)
    if has_unreadable and quote.subtotal_stated is None:
        only_ambiguous = bool(missing) and all(rid in ambiguous_neg_ids for rid in missing)
        if not only_ambiguous:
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
    gross_rows = _gross_row_evidence(quote) or _inclusive_unit_prices(quote)
    if gross_rows:
        findings.append(MathFinding(
            code="GROSS_ROWS_INCONCLUSIVE", severity="amber",
            message="The row amounts match the total including tax. The printed subtotal plus GST "
                    "also matches. Confirm whether the row amounts include GST.",
        ))
    for idx, item in enumerate(quote.line_items, start=1):
        if gross_rows or not item.readable or item.id in ambiguous_neg_ids:
            continue
        if item.quantity is not None and item.rate is not None and item.amount is not None:
            expected = _q(item.quantity * item.rate)
            actual = _q(item.amount)
            if item.item_type == "discount":
                expected = abs(expected)
                actual = abs(actual)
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
                            f"but the printed amount is ₹{actual}. The difference is ₹{abs(delta)}."
                        ),
                    )
                )

    # 2. Duplicate rows (same normalized description + same amount)
    seen: dict[tuple[str, Decimal], list[str]] = defaultdict(list)
    for item in quote.line_items:
        if not item.readable or item.amount is None or item.id in ambiguous_neg_ids:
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
        if not item.readable or item.item_type in {"tax", "discount"} or item.id in ambiguous_neg_ids:
            continue
        if item.amount is not None:
            item_amounts.append(_q(item.amount))

    computed_subtotal = _q(sum(item_amounts, Decimal("0.00")))
    discount_in_subtotal = False

    if quote.subtotal_stated is not None and not negative_stated_subtotal and not gross_rows:
        stated_sub = _q(quote.subtotal_stated)
        if has_unreadable:
            row_ref = (
                f"Row {_format_row_numbers(missing_nums)} needs review or is missing an amount"
                if len(missing_nums) == 1
                else f"Rows {_format_row_numbers(missing_nums)} need review or are missing amounts"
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
                        f"Confirmed items sum to ₹{computed_subtotal}."
                    ),
                )
            )
        else:
            net_after_row_discount = _q(computed_subtotal - row_discount_total)
            if (
                row_discount_total > 0
                and not discount_conflict
                and not discount_unreadable
                and not _mismatch(net_after_row_discount, stated_sub)
            ):
                # Stated subtotal is already net of line-item credits/discounts; do not deduct again.
                discount_in_subtotal = True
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
    base_for_tax = (
        _q(quote.subtotal_stated)
        if quote.subtotal_stated is not None and not negative_stated_subtotal
        else computed_subtotal
    )
    discount_uncertain = discount_conflict or discount_unreadable
    discount_to_subtract = (
        Decimal("0.00")
        if discount_in_subtotal or effective_discount is None
        else effective_discount
    )
    taxable_base = _q(max(Decimal("0.00"), base_for_tax - discount_to_subtract))

    inclusive_rows = [
        i.id for i in quote.line_items
        if i.readable and i.id not in ambiguous_neg_ids
        and (_has_inclusive_gst(i.description) or _has_inclusive_gst(i.raw_text or ""))
    ]
    rates = {t.rate_percent for t in quote.tax_lines}
    unknown_base = (
        bool(inclusive_rows)
        # An advance settles part of a balance. It does not establish which rows are taxable.
        or quote.vendor_type in {"hospital", "import", "export"}
        or any(i.item_type == "discount" and re.search(r"\b(?:advance|deposit|paid)\b", i.description, re.I)
               for i in quote.line_items)
        or len(rates) > 1
        or (has_unreadable and quote.subtotal_stated is None)
        or negative_stated_subtotal
        or discount_uncertain
    )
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
        if idx in negative_tax_idxs:
            continue
        if tax.amount is not None:
            tax_total = _q(tax_total + _q(tax.amount))
        norm_label = _norm_desc(tax.label)
        rate_key = str(_q(tax.rate_percent)) if tax.rate_percent is not None else ""
        seen_taxes[(norm_label, rate_key)].append(idx)

        if tax.taxable_base is None and unknown_base:
            continue
        line_base = taxable_base if tax.taxable_base is None else _q(tax.taxable_base)
        if tax.rate_percent is not None and tax.amount is not None and line_base >= 0:
            exact_tax = line_base * tax.rate_percent / Decimal("100")
            expected_tax = _q(exact_tax)
            actual_tax = _q(tax.amount)
            delta = _q(actual_tax - expected_tax)
            # A tie rounded down is one paisa below half-up, never an overcharge.
            if exact_tax - actual_tax == Decimal("0.005") and delta == Decimal("-0.01"):
                tax_incomplete = True
                findings.append(MathFinding(
                    code="TAX_INCONCLUSIVE", severity="amber", tax_index=idx,
                    expected=expected_tax, actual=actual_tax, delta=delta,
                    message=f"{tax.label} comes to ₹{exact_tax.normalize():f} before rounding. "
                            f"The bill shows ₹{actual_tax}. Rounding half up gives ₹{expected_tax}.",
                ))
                continue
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

    itemized = set()
    if not (inclusive_rows or has_red or has_unreadable or gross_rows or tax_incomplete):
        itemized = _itemized_gst_labels(quote, item_amounts, tax_total)
    double_gst_flagged = False
    for (norm_label, rate_key), idxs in seen_taxes.items():
        if len(idxs) > 1 and norm_label not in itemized:
            bases = {quote.tax_lines[i].taxable_base for i in idxs}
            if quote.ocr_review and len(bases - {None}) > 1 and not inclusive_rows:
                findings.append(MathFinding(
                    code="TAX_INCONCLUSIVE", severity="amber",
                    message=f"{norm_label} appears on different taxable amounts. "
                            "Match each charge to its goods or slab before treating it as repeated tax.",
                ))
                tax_incomplete = True
                continue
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
    if (
        quote.total_stated is not None
        and not negative_stated_total
        and not negative_stated_subtotal
        and not missing_tax
        and not discount_uncertain
    ):
        stated_total = _q(quote.total_stated)
        expected_total = _q(base_for_tax + tax_total - discount_to_subtract)
        delta = _q(stated_total - expected_total)
        if _mismatch(expected_total, stated_total):
            if has_unreadable and quote.subtotal_stated is None:
                findings.append(
                    MathFinding(
                        code="TOTAL_INCONCLUSIVE",
                        severity="amber",
                        row_ids=missing,
                        expected=expected_total,
                        actual=stated_total,
                        delta=delta,
                        message=(
                            f"Cannot fully verify stated total ₹{stated_total} because at least one row "
                            f"needs review. Confirmed subtotal + taxes − discount = ₹{expected_total}."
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
                            f"Subtotal ₹{base_for_tax} + taxes ₹{tax_total} − discount ₹{discount_to_subtract} "
                            f"= ₹{expected_total}, but stated total is ₹{stated_total} (off by ₹{delta})."
                        ),
                    )
                )

    if quote.ocr_review:
        # A printed rate can be per pack or before a scheme discount. Keep the
        # row link, but don't aggregate a conditional calculation as a loss.
        reviewed = []
        for f in findings:
            if f.code == "ROW_ARITHMETIC_MISMATCH" and quote.ocr_review != "verified":
                reviewed.append(MathFinding(
                    code="RATE_BASIS_INCONCLUSIVE", severity="amber", row_ids=f.row_ids,
                    message=f"Row {row_num_map[f.row_ids[0]]}: quantity × rate gives ₹{f.expected} "
                            f"and the line shows ₹{f.actual}. Check pack size, units and discounts.",
                ))
            elif (f.code in {"SUBTOTAL_MISMATCH", "TAX_RATE_MISMATCH"} and f.delta is not None
                  and len(items) > 1 and abs(f.delta) <= min(Decimal("0.005") * len(items), Decimal("0.50"))):
                # Summing rounded lines may differ from rounding their sum. Keep
                # the observed difference for inspection, never declare it correct.
                part = "subtotal" if f.tax_index is None else f"tax line {f.tax_index + 1}"
                reviewed.append(MathFinding(
                    code="ROUNDING_INCONCLUSIVE", severity="amber", tax_index=f.tax_index,
                    message=f"The {part} differs by ₹{abs(f.delta)}. Check per-line rounding before disputing it.",
                ))
            elif (f.code in {"SUBTOTAL_MISMATCH", "TAX_RATE_MISMATCH", "TOTAL_MISMATCH"}
                  and (quote.ocr_review == "pending" or has_unreadable or discount_uncertain)):
                # Keep a specific review trail without quoting a speculative delta.
                hints = {
                    "TOTAL_MISMATCH": "Check whether the total is a running balance, a rounded amount or the final amount due.",
                    "SUBTOTAL_MISMATCH": "The visible rows do not reconcile with the subtotal. Check for other pages, credits and rounding.",
                    "TAX_RATE_MISMATCH": f"Check tax line {(f.tax_index or 0) + 1} against its own taxable base, slab and rounding.",
                }
                reviewed.append(MathFinding(code="SOURCE_INCONCLUSIVE", severity="amber",
                    tax_index=f.tax_index, message=hints[f.code]))
            else:
                reviewed.append(f)
        findings = reviewed
        has_red = any(f.severity == "red" for f in findings)
        if quote.ocr_review == "pending":
            findings.insert(0, MathFinding(
                code="DOCUMENT_INCONCLUSIVE", severity="amber",
                message="Check all pages, overwritten figures, credits and tax amounts. "
                        "Verify the final payable amount rather than a carried balance.",
            ))
            return findings, "inconclusive"

    has_unresolved_review = (
        any(f.code in {"RATE_BASIS_INCONCLUSIVE", "ROUNDING_INCONCLUSIVE"} for f in findings)
        or gross_rows or has_unreadable
        or bool(ambiguous_neg_ids)
        or bool(negative_tax_idxs)
        or negative_stated_subtotal
        or negative_stated_total
        or discount_uncertain
    )
    if has_red:
        status: MathStatus = "issues"
    elif has_unresolved_review or (tax_incomplete and not any(f.code == "POSSIBLE_DOUBLE_GST" for f in findings)):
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
    neg = q < 0
    whole, cents = f"{abs(q):.2f}".split(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.append(whole[-2:])
        whole = whole[:-2]
    formatted = ",".join(reversed(groups)) + (f".{cents}" if cents != "00" else "")
    return f"{'-' if neg else ''}₹{formatted}"


def subtotal_conflicts_with_matching_total(quote: Quote, findings: list[MathFinding]) -> bool:
    """True when SUBTOTAL_MISMATCH + TOTAL_MISMATCH both fire because subtotal_stated is wrong
    while the final total_stated actually agrees with items + taxes - discount."""
    red_codes = {f.code for f in findings if f.severity == "red"}
    if not {"SUBTOTAL_MISMATCH", "TOTAL_MISMATCH"}.issubset(red_codes):
        return False
    if quote.subtotal_stated is None or quote.total_stated is None:
        return False
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    if not items or any(not i.readable or i.amount is None or is_ambiguous_negative_item(i) for i in items):
        return False
    if any(t.amount is None or is_ambiguous_negative_tax(t) for t in quote.tax_lines):
        return False
    effective_discount, _, disc_conflict, disc_unreadable = resolve_quote_discount(quote)
    if disc_conflict or disc_unreadable:
        return False
    items_sum = _q(sum((_q(i.amount) for i in items if i.amount is not None), Decimal("0.00")))
    tax_sum = _q(sum((_q(t.amount) for t in quote.tax_lines if t.amount is not None), Decimal("0.00")))
    discount = effective_discount if effective_discount is not None else Decimal("0.00")
    direct_total = _q(items_sum + tax_sum - discount)
    return not _mismatch(direct_total, _q(quote.total_stated))


def audit_totals(quote: Quote, findings: list[MathFinding], flags: list[RowFlag]) -> dict[str, Any]:
    items = [i for i in quote.line_items if i.item_type not in {"tax", "discount"}]
    item_sum = None
    if items and all(i.readable and i.amount is not None and not is_ambiguous_negative_item(i) for i in items):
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

    flagged = {
        f.row_id
        for f in flags
        if f.label not in {"clear", "abstain", "unreadable", "math_mismatch", "check_negative"}
    }
    discount, _, _, _ = resolve_quote_discount(quote)
    return {
        "item_sum": item_sum,
        "credit_total": discount or None,
        "math_discrepancy_total": None if quote.ocr_review and not red_with_delta and any(
            f.code.endswith("_INCONCLUSIVE") for f in findings
        ) else math_discrepancy_total,
        "math_discrepancy_conflict": math_discrepancy_conflict,
        "clarify_exposure_total": sum(
            (
                _q(i.amount)
                for i in quote.line_items
                if i.readable and not is_ambiguous_negative_item(i) and i.id in flagged and i.amount is not None
            ),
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
    if quote.ocr_review == "pending":
        return ("सभी पन्नों की रकम, छूट और आखिरी कुल मिलाकर देखें। अभी अंतर की पुष्टि नहीं हुई है।"
                if lang == "hi-IN" else
                "Check all pages, credits and the final amount in Items. No difference is confirmed yet.")
    totals = audit_totals(quote, math_findings, [])
    red_total: Decimal | None = totals["math_discrepancy_total"]
    separate_checks = red_total is None
    subtotal_conflict = subtotal_conflicts_with_matching_total(quote, math_findings)
    red_count = sum(1 for f in math_findings if f.severity == "red")
    has_amber_math = any(f.severity == "amber" for f in math_findings)
    unreadable_count = sum(
        1 for i in quote.line_items
        if i.item_type not in {"tax", "discount"}
        and (not i.readable or i.amount is None or is_ambiguous_negative_item(i))
    )
    has_incomplete = unreadable_count > 0 or any(f.code.endswith("_INCONCLUSIVE") for f in math_findings)
    no_reference = (not has_incomplete and quote.total_stated is None and quote.subtotal_stated is None
                    and not quote.tax_lines and bool(quote.line_items))
    bill = quote.vendor_type in {"pharmacy", "retail", "lab", "caterer"} or (
        quote.document_type.lower() in {"invoice", "bill", "final bill"})

    sub_finding = next((f for f in math_findings if f.code == "SUBTOTAL_MISMATCH"), None)
    total_str = _fmt_rupee(quote.total_stated) if quote.total_stated is not None else ""

    has_gstin_issue = any(r.code in {"GST_WITHOUT_GSTIN", "INVALID_GSTIN"} for r in rule_findings)
    has_comp_issue = any(r.code == "COMPOSITION_DEALER_GST" for r in rule_findings)
    has_28_issue = any(r.code == "AUTO_PARTS_GST_28_POST_SEPT2025" for r in rule_findings)
    check_package = any(r.code == "SEPARATE_CHARGE" for r in rule_findings)

    if lang == "hi-IN":
        doc_label = {"landlord": "जमा राशि हिसाब", "hospital": "अस्पताल के बिल",
                     "import": "आयात बिल", "export": "निर्यात बिल"}.get(quote.vendor_type, "बिल" if bill else "एस्टीमेट")
        prefix = f"इस {total_str} के {doc_label} में " if total_str else f"इस {doc_label} में "
        parts: list[str] = []
        if math_status == "inconclusive" and any(f.code == "GROSS_ROWS_INCONCLUSIVE" for f in math_findings):
            parts.append("जोड़ कर सहित कुल रकम से मिलता है। पुष्टि करें कि हर मद की रकम में जीएसटी शामिल है।")
        elif math_status == "inconclusive" and any(f.code == "RATE_BASIS_INCONCLUSIVE" for f in math_findings):
            parts.append("मात्रा, पैक की दर और छूट की पुष्टि करें।")
        elif math_status == "inconclusive" and any(f.code == "ROUNDING_INCONCLUSIVE" for f in math_findings):
            parts.append("हर लाइन की रकम को राउंड करने का तरीका पूछें।")
        elif math_status == "inconclusive":
            parts.append("जोड़ से मिलाने के लिए अलग से कुल रकम नहीं दी गई है।" if no_reference
                         else "कुछ लाइनें अधूरी हैं, इसलिए कुल जोड़ की पुष्टि नहीं हो सकी।")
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

        if check_package:
            parts.append("अलग से जोड़े गए शुल्क पैकेज में शामिल हैं या नहीं, इसकी पुष्टि करें।")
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

    doc_label = {"landlord": "deposit settlement", "hospital": "hospital bill",
                 "import": "import bill", "export": "export bill"}.get(quote.vendor_type, "bill" if bill else "estimate")
    prefix = f"On this {total_str} {doc_label}, " if total_str else f"On this {doc_label}, "
    parts = []
    if math_status == "inconclusive" and any(f.code == "GROSS_ROWS_INCONCLUSIVE" for f in math_findings):
        parts.append("the row amounts match the total with tax. Confirm whether they include GST.")
    elif math_status == "inconclusive" and any(f.code == "RATE_BASIS_INCONCLUSIVE" for f in math_findings):
        parts.append("check the quantity, pack rate and discounts before disputing a line amount.")
    elif math_status == "inconclusive" and any(f.code == "ROUNDING_INCONCLUSIVE" for f in math_findings):
        parts.append("check how each line was rounded before disputing the difference.")
    elif math_status == "inconclusive":
        parts.append("there is no separate total to check against the items." if no_reference
                     else "some rows are incomplete so totals cannot be verified yet.")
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
        if total_str:
            prefix = f"The stated {doc_label} total is {total_str}. "
            parts.append(f"The arithmetic difference is {_fmt_rupee(red_total)}.")
        else:
            parts.append(f"the amounts differ by {_fmt_rupee(red_total)}.")
        if unreadable_count > 0:
            row_word = "row is" if unreadable_count == 1 else "rows are"
            parts.append(f"{unreadable_count} unreadable {row_word} still incomplete, so totals remain unverified.")
        elif has_incomplete:
            parts.append("Some other rows are still incomplete.")
    elif has_amber_math:
        parts.append("review the highlighted billing checks before confirming.")
    else:
        parts.append("the listed arithmetic reconciles cleanly.")

    if check_package:
        parts.append("Ask which separately billed charges the package already covers.")
    if has_comp_issue:
        parts.append("A composition dealer cannot charge GST.")
    elif has_gstin_issue:
        parts.append("GST is billed without a verified GSTIN.")
    elif has_28_issue:
        parts.append("Check why 28% GST is billed instead of the 18% auto-parts slab.")

    if subtotal_conflict:
        parts.append("Confirm the right subtotal before paying.")
    elif red_count:
        parts.append("Request a corrected bill listing each charge separately.")
    return (prefix + " ".join(parts))[:320]
