"""Compare a disputed invoice with a separately entered paid receipt."""
from decimal import Decimal
import re
from unicodedata import normalize

from pydantic import BaseModel, StrictBool

from app.diff_engine import _checked_amount, _reconcile
from app.math_engine import is_ambiguous_negative_item, is_ambiguous_negative_tax
from app.numbers import quantize_inr
from app.schemas import LedgerNumber, Quote


class ReceiptRequest(BaseModel, extra="forbid"):
    invoice: Quote
    receipt: Quote
    paid: LedgerNumber
    same_work: StrictBool


def _label(value: str | None) -> str:
    return " ".join(normalize("NFC", value or "").split())


def _ledger(doc: Quote) -> dict[str, tuple]:
    if doc.ocr_review in {"pending", "amounts"} or doc.total_stated is None:
        raise ValueError("Check quantities and rates and enter both printed totals.")
    amounts = [doc.subtotal_stated, doc.total_stated, doc.discount,
               *(r.amount for r in doc.line_items), *(t.amount for t in doc.tax_lines)]
    if any(v is not None and (abs(v) >= 10**14 or v != quantize_inr(v)) for v in amounts):
        raise ValueError("Check amount size and use at most two decimal places for rupee amounts.")
    if any(abs(v) >= 10**14 for r in doc.line_items for v in (r.quantity, r.rate) if v is not None):
        raise ValueError("Check the size of quantities and rates.")
    if doc.vendor_type in {"hospital", "landlord"} and (
        doc.discount or any(row.item_type == "discount" for row in doc.line_items)
    ):
        raise ValueError("Separate advances and deposits from the price before checking a reduction.")
    if any(
        row.item_type == "discount"
        and re.search(r"\b(?:advance|deposit|paid|part[\s-]*payment)\b", _label(row.description), re.I)
        for row in doc.line_items
    ):
        raise ValueError("Separate advances and deposits from the price before checking a reduction.")
    if (any(map(is_ambiguous_negative_item, doc.line_items))
            or any(map(is_ambiguous_negative_tax, doc.tax_lines))
            or _checked_amount(doc) is None or _reconcile(doc, "Bill", [])[1] != doc.total_stated):
        raise ValueError("Resolve missing figures or conflicting totals on both documents.")
    scope = {}
    for row in doc.line_items:
        if row.item_type == "discount":
            continue
        key = _label(row.description)
        if key in scope or row.quantity is None or row.quantity <= 0:
            raise ValueError("Enter positive quantities and distinguish repeated items on each bill.")
        if row.rate is not None and quantize_inr(row.quantity * row.rate) != row.amount:
            raise ValueError("Check the quantity, rate and amount on each line.")
        scope[key] = (row.quantity, _label(row.unit), row.item_type)
    return scope


def check_receipt(req: ReceiptRequest) -> dict[str, str]:
    original, receipt = req.invoice, req.receipt
    if not req.same_work:
        raise ValueError("Check that both documents cover the same completed work and vendor.")
    try:
        same_lines = _ledger(original) == _ledger(receipt)
    except ArithmeticError as exc:
        raise ValueError("Check the size and precision of the printed figures.") from exc
    if not same_lines or original.vendor_type != receipt.vendor_type:
        raise ValueError("Scope differs. Check item names, types, units and quantities. Removed work cannot count as savings.")
    if req.paid != receipt.total_stated or req.paid <= 0:
        raise ValueError("The full amount paid must match the receipt total.")
    difference: Decimal = original.total_stated - req.paid
    return {
        "invoice": str(quantize_inr(original.total_stated)),
        "paid": str(quantize_inr(req.paid)),
        "reduction": str(quantize_inr(max(Decimal(0), difference))),
    }
