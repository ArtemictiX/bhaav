from __future__ import annotations

import unicodedata
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from app.math_engine import (
    _mismatch,
    audit_math,
    is_ambiguous_negative_item,
    is_ambiguous_negative_tax,
    resolve_quote_discount,
)
from app.numbers import quantize_inr as _q
from app.schemas import BudgetPreviewRequest, CompareResult, DiffFinding, LineItem, Quote, ServiceRequest
from app.sectors import resolve_sector, sector_checks


def _effective_row_amount(row: LineItem) -> Decimal | None:
    if row.amount is None:
        return None
    amt = _q(row.amount)
    return -abs(amt) if row.item_type == "discount" else amt


def _percent(delta: Decimal, base: Decimal) -> Decimal | None:
    if base <= 0:
        return None
    return (delta * 100 / base).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFC", text.casefold())
    cleaned = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in normalized)
    return set(cleaned.split())


def _norm(text: str) -> str:
    return " ".join(sorted(_tokens(text)))


def _similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    if _norm(a) == _norm(b):
        return 1.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 0.0


def _reconcile(doc: Quote, name: str, findings: list[DiffFinding]) -> tuple[Decimal, Decimal]:
    """Compute from independent rows. A printed subtotal is evidence, never a fallback."""
    zero = Decimal("0.00")
    subtotal = sum(
        (_q(i.amount) for i in doc.line_items
         if i.item_type not in {"tax", "discount"} and i.amount is not None), zero
    )
    taxes = sum((_q(t.amount) for t in doc.tax_lines if t.amount is not None), zero)
    effective_discount, row_discount, disc_conflict, disc_unreadable = resolve_quote_discount(doc)
    if disc_conflict or disc_unreadable:
        findings.append(DiffFinding(
            code="DISCOUNT_CONFLICT", severity="red",
            description=f"{name} discount",
            message=(
                f"{name} has conflicting line-item and summary discounts. "
                "Confirm which discount applies before comparing totals."
            ),
        ))
    discount = effective_discount if effective_discount is not None else zero
    computed = _q(subtotal + taxes - discount)
    expected_subtotal = subtotal
    if (
        row_discount > 0
        and not disc_conflict
        and not disc_unreadable
        and doc.subtotal_stated is not None
        and not _mismatch(_q(subtotal - row_discount), _q(doc.subtotal_stated))
    ):
        expected_subtotal = _q(subtotal - row_discount)
    for label, stated, expected in (
        ("subtotal", doc.subtotal_stated, expected_subtotal),
        ("total", doc.total_stated, computed),
    ):
        if stated is not None and _mismatch(expected, _q(stated)):
            findings.append(DiffFinding(
                code=f"{label.upper()}_CONFLICT", severity="red",
                description=f"{name} {label}",
                message=f"{name} shows ₹{_q(stated)} for the {label}. The ledger gives ₹{expected}.",
            ))
    return (_q(doc.total_stated) if doc.total_stated is not None else computed), computed


def _checked_amount(doc: Quote) -> Decimal | None:
    charges = [i for i in doc.line_items if i.item_type not in {"discount", "tax"}]
    if not charges or len({i.id for i in doc.line_items}) != len(doc.line_items):
        return None
    if any(not i.readable or i.amount is None or not _tokens(i.description) or i.item_type == "tax"
           for i in doc.line_items) or any(t.amount is None for t in doc.tax_lines):
        return None
    resolved, _ = resolve_sector(doc)
    findings, _ = audit_math(resolved)
    conflicts: list[DiffFinding] = []
    amount, _ = _reconcile(resolved, "Document", conflicts)
    if conflicts or findings or amount <= 0:
        return None
    return amount


def budget_preview(req: BudgetPreviewRequest) -> dict[str, str]:
    """What-if only. Never change a quote, approve work or log a saving."""
    quote, _ = resolve_sector(req.quote)
    baseline = _checked_amount(quote)
    if baseline is None:
        raise ValueError("Resolve incomplete items or conflicting figures before planning.")
    chosen = set(req.reconsider)
    if len(chosen) != len(req.reconsider):
        raise ValueError("Choose each charge only once.")
    if chosen and (quote.vendor_type in {"hospital", "lab", "pharmacy", "landlord"}
                   or quote.discount or any(r.item_type == "discount" for r in quote.line_items)):
        raise ValueError("Ask for a revised written estimate before adjusting these charges.")
    priced_charges = [row for row in quote.line_items
                      if row.item_type not in {"discount", "tax"} and row.amount is not None and row.amount > 0]
    lines = [(i, row.amount) for i, row in enumerate(quote.line_items, 1)
             if row.id in chosen and row.item_type not in {"discount", "tax"}
             and row.amount is not None and row.amount > 0]
    if len(lines) != len(chosen):
        raise ValueError("Choose only priced charges from this estimate.")
    possible = sum((_q(amount) for _, amount in lines), Decimal("0.00"))
    projected = _q(baseline - possible)
    if projected <= 0 or (chosen and len(chosen) >= len(priced_charges)):
        raise ValueError("Keep at least one charge in the estimate.")
    reserve = _q(req.reserve)
    spendable = _q(max(Decimal("0.00"), _q(req.target) - reserve))
    gap = _q(projected - spendable)
    # Plan against the full written quote until a revised price exists.
    funding_gap = max(Decimal("0.00"), _q(baseline + reserve - req.target))
    instalments = {f"monthly_{months}": str((funding_gap / months).quantize(
        Decimal("0.01"), rounding=ROUND_CEILING)) for months in (3, 6, 12)}
    references = ", ".join(f"{i} (₹{_q(amount)})" for i, amount in lines)
    request = (f"Could you confirm whether the following lines are optional? {references}. "
               "Please quote the revised total including tax if we leave them out. "
               "Wait for my approval before changing the work.") if lines else (
               "Please confirm the full cost including fees and tax before I decide.")
    return {"baseline": str(baseline), "selected": str(possible), "projected": str(projected),
            "reserve": str(reserve), "spendable": str(spendable), **instalments,
            "funding_gap": str(funding_gap),
            "shortfall": str(max(gap, Decimal("0.00"))),
            "headroom": str(max(-gap, Decimal("0.00"))), "message": request}


def prepare_service_note(req: ServiceRequest) -> dict[str, str]:
    quote, _ = resolve_sector(req.quote)
    base = _checked_amount(quote)
    if base is None:
        raise ValueError("Check the items, taxes and totals before setting a spending limit.")
    ceiling = _q(base + req.extra_limit)
    checks = sector_checks(quote)
    unclear = [str(idx) for idx, row in enumerate(quote.line_items, 1)
               if row.item_type not in {"discount", "tax"} and (row.id in checks or
                   any(term in row.description.casefold() for term in
                       ("service charge", "labour", "labor", "misc", "handling", "lump sum", "extra")))]
    parts = [f"I have ₹{base} from this estimate. Please confirm in writing what it includes, with any fees and tax."]
    if unclear:
        noun = "line" if len(unclear) == 1 else "lines"
        parts.append(f"Please itemise the charges on {noun} " + ", ".join(unclear) + ".")
    parts.append(f"Please ask me before adding anything new or if the total will exceed ₹{ceiling}.")
    if req.ready_by:
        parts.append(f"Can you finish by {req.ready_by} on the service day? Please tell me about delays.")
    else:
        parts.append("When will it be ready?")
    parts.append("Please send the agreed details and any changes to both billing and me.")
    return {"baseline": str(base), "ceiling": str(ceiling), "message": " ".join(parts)}


def compare_quotes(estimate: Quote, final_bill: Quote, extra_limit: Decimal | None = None) -> CompareResult:
    """Deterministic Job Card / Estimate vs Final Bill diff engine (zero LLM)."""
    for name, doc in (("estimate", estimate), ("final bill", final_bill)):
        if doc.ocr_review == "pending":
            raise ValueError(f"Check all pages, amounts and credits on the {name} before comparing.")
        if any(is_ambiguous_negative_item(i) for i in doc.line_items):
            raise ValueError(
                f"Cannot compare yet. Confirm negative amounts on the {name} as either a credit/discount or a positive charge."
            )
        if any(is_ambiguous_negative_tax(t) for t in doc.tax_lines):
            raise ValueError(f"Cannot compare yet. Confirm negative tax figures on the {name}.")
        if (doc.subtotal_stated is not None and doc.subtotal_stated < 0) or (
            doc.total_stated is not None and doc.total_stated < 0
        ):
            raise ValueError(f"Cannot compare yet. Confirm negative totals on the {name}.")
        items = [i for i in doc.line_items if i.item_type not in {"tax", "discount"}]
        if not items or any(not i.readable or i.amount is None or not _tokens(i.description) for i in items):
            raise ValueError(f"Cannot compare yet. Check missing descriptions or amounts on the {name}.")
        discount_rows = [i for i in doc.line_items if i.item_type == "discount"]
        if any(not i.readable or i.amount is None or not _tokens(i.description) for i in discount_rows):
            raise ValueError(f"Cannot compare yet. Check missing discount or credit amounts on the {name}.")
        if any(t.amount is None for t in doc.tax_lines):
            raise ValueError(f"Enter the missing tax amount on the {name}.")
    findings: list[DiffFinding] = []
    est_rows: list[LineItem] = [i for i in estimate.line_items if i.readable]
    used_est_ids: set[str] = set()

    for f_row in final_bill.line_items:
        if not f_row.readable:
            continue
        best_match: LineItem | None = None
        best_score = 0.0
        for e_row in est_rows:
            if e_row.id in used_est_ids:
                continue
            score = _similarity(e_row.description, f_row.description)
            if score > best_score or (score == best_score and _effective_row_amount(e_row) == _effective_row_amount(f_row)):
                best_score = score
                best_match = e_row

        if best_match is None or best_score < 0.65:
            amt = _effective_row_amount(f_row)
            findings.append(
                DiffFinding(
                    code="UNAPPROVED_NEW_ITEM",  # Legacy API code, approval is unknown.
                    severity="amber",
                    estimate_row_id=None,
                    final_row_id=f_row.id,
                    description=f_row.description,
                    estimate_amount=Decimal("0.00"),
                    final_amount=amt,
                    delta=amt,
                    pct_change=None,
                    message=(
                        f"Unmatched item '{f_row.description}'"
                        + (f" (₹{amt})" if amt is not None else "")
                        + " — check for a renamed item or confirm authorization."
                    ),
                )
            )
            continue

        used_est_ids.add(best_match.id)

        # Quantity increase check
        if (
            best_match.quantity is not None
            and f_row.quantity is not None
            and f_row.quantity > best_match.quantity
        ):
            findings.append(
                DiffFinding(
                    code="QTY_INCREASE",
                    severity="amber",
                    estimate_row_id=best_match.id,
                    final_row_id=f_row.id,
                    description=f_row.description,
                    estimate_amount=_q(best_match.amount) if best_match.amount is not None else None,
                    final_amount=_q(f_row.amount) if f_row.amount is not None else None,
                    delta=_q(f_row.amount - best_match.amount)
                    if f_row.amount is not None and best_match.amount is not None
                    else None,
                    pct_change=None,
                    message=(
                        f"Quantity for '{f_row.description}' increased from "
                        f"{_q(best_match.quantity)} to {_q(f_row.quantity)}."
                    ),
                )
            )

        # Price creep check
        e_amt = _effective_row_amount(best_match)
        f_amt = _effective_row_amount(f_row)
        if e_amt is not None and f_amt is not None:
            delta = _q(f_amt - e_amt)
            if delta != 0:
                pct = _percent(delta, e_amt)
                sev = "red" if (delta > Decimal("500.00") or (pct is not None and pct > 10.0)) else "amber"
                findings.append(
                    DiffFinding(
                        code="PRICE_CREEP" if delta > 0 else "AMOUNT_DECREASE",
                        severity=sev,  # type: ignore[arg-type]
                        estimate_row_id=best_match.id,
                        final_row_id=f_row.id,
                        description=f_row.description,
                        estimate_amount=e_amt,
                        final_amount=f_amt,
                        delta=delta,
                        pct_change=pct,
                        message=(
                            f"'{f_row.description}' changed from ₹{e_amt} to ₹{f_amt} "
                            f"(₹{delta}" + (f", {pct}%" if pct is not None else "") + ")."
                        ),
                    )
                )

    for item in est_rows:
        if item.id not in used_est_ids:
            findings.append(DiffFinding(
                code="ESTIMATE_ONLY", severity="amber", estimate_row_id=item.id,
                description=item.description, estimate_amount=_effective_row_amount(item),
                message="Estimate item has no matching final row. Check for a rename or removal.",
            ))

    before = len(findings)
    est_total, est_computed = _reconcile(estimate, "Estimate", findings)
    fin_total, fin_computed = _reconcile(final_bill, "Final bill", findings)
    conflict = len(findings) > before
    total_delta = None if conflict else _q(fin_total - est_total)
    total_pct = _percent(total_delta, est_total) if total_delta is not None else None

    if total_delta:
        findings.append(
            DiffFinding(
                code="TOTAL_CREEP" if total_delta > 0 else "TOTAL_DECREASE",
                severity="red" if total_delta > 0 else "amber",
                description="Grand Total",
                estimate_amount=est_total,
                final_amount=fin_total,
                delta=total_delta,
                pct_change=total_pct,
                message=(
                    f"Final bill (₹{fin_total}) is ₹{abs(total_delta)} {'above' if total_delta > 0 else 'below'} the estimate (₹{est_total})"
                    + (f" ({total_pct}%)." if total_pct is not None else ".")
                ),
            )
        )

    if conflict:
        summary = "Check the conflicting amounts before comparing totals."
    elif total_delta:
        direction = "higher" if total_delta > 0 else "lower"
        summary = f"Final bill is ₹{abs(total_delta)} {direction} than the estimate."
    else:
        summary = f"Both totals are ₹{fin_total}."
        if findings:
            summary += " Review line item changes."

    # A lower price on another line can mask new work. Never infer permission from a net delta.
    changed = {f.final_row_id for f in findings
               if f.code in {"UNAPPROVED_NEW_ITEM", "QTY_INCREASE", "PRICE_CREEP"}}
    scope_rows = [idx for idx, item in enumerate(final_bill.line_items, 1)
                  if item.id in changed and item.item_type not in {"discount", "tax"}]
    limit = over = None
    question = []
    if extra_limit is not None and not conflict:
        base, billed = _checked_amount(estimate), _checked_amount(final_bill)
        if base is not None and billed is not None:
            limit = _q(base + extra_limit)
            over = max(Decimal("0.00"), _q(billed - limit))
            if over:
                question.append(f"The bill is ₹{over} above my ₹{limit} review limit. Please explain the difference.")
    if scope_rows:
        refs = ", ".join(map(str, scope_rows))
        noun = "line" if len(scope_rows) == 1 else "lines"
        question.append(f"Could you match final bill {noun} {refs} to the original order and share any approval for changes?")
    return CompareResult(
        review_limit=str(limit) if limit is not None else None,
        above_limit=str(over) if over is not None else None,
        scope_rows=scope_rows, billing_question=" ".join(question) or None,
        estimate_total=est_total,
        final_total=fin_total,
        estimate_computed=est_computed,
        final_computed=fin_computed,
        has_conflict=conflict,
        total_delta=total_delta,
        total_pct_change=total_pct,
        findings=findings,
        summary=summary,
    )
