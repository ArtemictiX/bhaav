from __future__ import annotations

import unicodedata
from decimal import ROUND_HALF_UP, Decimal

from app.math_engine import _mismatch
from app.schemas import CompareResult, DiffFinding, LineItem, Quote

CENT = Decimal("0.01")



def _q(val: Decimal) -> Decimal:
    return val.quantize(CENT, rounding=ROUND_HALF_UP)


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
    computed = _q(subtotal + taxes - _q(doc.discount or zero))
    for label, stated, expected in (
        ("subtotal", doc.subtotal_stated, subtotal),
        ("total", doc.total_stated, computed),
    ):
        if stated is not None and _mismatch(expected, _q(stated)):
            findings.append(DiffFinding(
                code=f"{label.upper()}_CONFLICT", severity="red",
                description=f"{name} {label}",
                message=f"{name} shows ₹{_q(stated)} for the {label}. The ledger gives ₹{expected}.",
            ))
    return (_q(doc.total_stated) if doc.total_stated is not None else computed), computed


def compare_quotes(estimate: Quote, final_bill: Quote) -> CompareResult:
    """Deterministic Job Card / Estimate vs Final Bill diff engine (zero LLM)."""
    for name, doc in (("estimate", estimate), ("final bill", final_bill)):
        items = [i for i in doc.line_items if i.item_type not in {"tax", "discount"}]
        if not items or any(not i.readable or i.amount is None or not _tokens(i.description) for i in items):
            raise ValueError(f"Cannot compare yet. Check missing descriptions or amounts on the {name}.")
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
            if score > best_score or (score == best_score and e_row.amount == f_row.amount):
                best_score = score
                best_match = e_row

        if best_match is None or best_score < 0.65:
            amt = _q(f_row.amount) if f_row.amount is not None else None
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
        if best_match.amount is not None and f_row.amount is not None:
            e_amt = _q(best_match.amount)
            f_amt = _q(f_row.amount)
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
                description=item.description, estimate_amount=item.amount,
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

    return CompareResult(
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
