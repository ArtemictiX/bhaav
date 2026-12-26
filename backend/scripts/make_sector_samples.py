"""Regenerate only the synthetic hospital and freight examples from backend/."""
import json

from app.schemas import LineItem, Quote
from scripts.make_synthetic_sample import SAMPLES_ROOT, _render_estimate

# Values model what was printed, including intentional errors. Never derive a printed
# total from the ledger or use a private scan as a demonstration asset.
EXAMPLES = {
    "hospital": (
        "Hospital bill", "INPATIENT BILLING SUMMARY", "Check package inclusions and an advance payment.",
        [
            ("Care package", None, None, 85000),
            ("Room charges", 3, 4000, 12000),
            ("Consumables", None, None, 9500),
            ("Advance paid", None, None, -25000),
        ], 106500, 25000, 81500,
    ),
    "import": (
        "Import bill", "IMPORT CLEARANCE AND FREIGHT", "Check the storage period and verify the duty receipt.",
        [
            ("Ocean freight", None, None, 146000),
            ("Customs duty", None, None, 96000),
            ("Storage days", 5, 4500, 18000),
            ("Agency fee", None, None, 12000),
        ], 272000, None, 272000,
    ),
    "export": (
        "Export bill", "EXPORT SHIPPING CHARGES", "Check the printed subtotal and origin fees.",
        [
            ("Air freight", None, None, 178000),
            ("Terminal handling", None, None, 22500),
            ("Documentation", None, None, 8500),
            ("Letter of credit fee", 1, 6000, 6000),
        ], 218000, None, 218000,
    ),
}


def build_sector_samples() -> None:
    for sector, (title, header, description, charges, subtotal, advance, total) in EXAMPLES.items():
        folder = SAMPLES_ROOT / f"synthetic_{sector}"
        folder.mkdir(parents=True, exist_ok=True)
        rows, items = [], []
        for i, (label, qty, rate, amount) in enumerate(charges):
            rows.append((str(i + 1), label, str(qty or "-"), f"{rate:,}" if rate else "-", f"{amount:,}", False))
            items.append(LineItem(
                id=f"r{i + 1}", description=label, quantity=qty, rate=rate, amount=amount,
                item_type="discount" if amount < 0 else "fee",
                bbox_norm=[0.062, (312 + i * 58) / 1140, 0.938, (356 + i * 58) / 1140],
            ))
        quote = Quote(document_type="invoice", vendor_type=sector, language="en-IN", line_items=items,
                      subtotal_stated=subtotal, discount=advance, total_stated=total)
        totals = [("Subtotal (INR)", f"{subtotal:,.2f}", False)]
        if advance:
            totals.append(("Advance paid", f"{advance:,.2f}", False))
        totals.append(("Amount due (INR)", f"{total:,.2f}", True))
        _render_estimate(folder / "image.png", header=header, subheader="ITEMISED BILL",
                         meta_line="All amounts in INR", rows=rows, totals=totals,
                         terms=["Synthetic figures for checking the bill layout and arithmetic."])
        for name, data in {
            "meta": dict(title=title, description=description, vendor_type=sector, synthetic=True),
            "preflight": dict(proceed_recommended=True, source="fixture", writing_style="printed"),
            "extract": quote.model_dump(mode="json"),
            "audit": {"decisions": {}},
        }.items():
            (folder / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build_sector_samples()
