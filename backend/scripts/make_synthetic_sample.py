"""Generate 3 clearly labeled SYNTHETIC Indian quote/estimate PNGs for demos.

1. synthetic_garage: Car clutch/service job card (Rs. 400 subtotal mismatch, Misc consumables,
   Clutch fitting overlap, GST without GSTIN, missing warranty & old-part return).
2. synthetic_landlord: Bengaluru 2BHK Move-Out Security Deposit Settlement (blanket 1-month
   painting deduction, Deep cleaning lump sum, duplicate Geyser servicing, GST without GSTIN).
3. synthetic_contractor: Home Painting Kaccha Estimate (2BHK painting lump sum missing sq.ft/brand,
   Wall putty 4 x 650 = 2900 row math error, Waterproofing incl. GST + separate GST double-tax,
   and 1 smudged unreadable row demonstrating honest 'Could not read this line').
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SAMPLES_ROOT = Path(__file__).resolve().parent.parent / "fixtures" / "samples"


def _load_font(size: int, bold: bool = False, *, numeric: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/seguisb.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
    ]
    candidates.append("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf")
    if numeric:
        candidates.insert(0, "C:/Windows/Fonts/consolab.ttf" if bold else "C:/Windows/Fonts/consola.ttf")
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default(size=size)


def _render_estimate(
    out_path: Path,
    *,
    header: str,
    subheader: str,
    meta_line: str,
    rows: list[tuple[str, str, str, str, str, bool]],
    totals: list[tuple[str, str, bool]],
    terms: list[str],
    paper_rgb: tuple[int, int, int] = (255, 255, 255),
) -> Path:
    width, height = 900, 1140
    img = Image.new("RGB", (width, height), paper_rgb)
    draw = ImageDraw.Draw(img)

    f_badge = _load_font(21, bold=True)
    f_title = _load_font(33, bold=True)
    f_sub = _load_font(19, bold=False)
    f_head = _load_font(21, bold=True)
    f_row = _load_font(22)
    f_number = _load_font(23, numeric=True)
    f_bold = _load_font(24, bold=True)
    f_total = _load_font(30, bold=True)
    f_amount = _load_font(25, bold=True, numeric=True)
    f_final = _load_font(32, bold=True, numeric=True)
    f_small = _load_font(18, bold=False)

    ink = (28, 30, 36)
    muted = (70, 80, 95)
    line_col = (180, 178, 170)

    draw.rectangle([28, 28, width - 28, height - 28], outline=line_col, width=2)
    draw.rectangle([50, 48, width - 50, 96], fill=(255, 232, 200), outline=(196, 110, 20), width=2)
    draw.text(
        (72, 59),
        "SYNTHETIC SAMPLE     /     FOR DEMONSTRATION ONLY",
        fill=(140, 65, 0),
        font=f_badge,
    )

    y = 128
    draw.text((64, y), header, fill=ink, font=f_title)
    y += 44
    draw.text((64, y), subheader, fill=muted, font=f_sub)
    y += 30
    draw.text((64, y), meta_line, fill=muted, font=f_sub)
    y += 42
    draw.line([56, y, width - 56, y], fill=ink, width=2)
    y += 18

    draw.text((64, y), "S.No", fill=ink, font=f_head)
    draw.text((135, y), "Description", fill=ink, font=f_head)
    # Row positions stay fixed so the source highlights still align with the fixtures.
    qty_edge, rate_edge, amount_edge = 566, 690, width - 64

    def number(right, baseline, text, font, colour=ink):
        draw.text((right, baseline), text, fill=colour, font=font, anchor="rs")

    for edge, title in zip((qty_edge, rate_edge, amount_edge), ("Qty", "Rate", "Amount")):
        number(edge, y + f_head.getmetrics()[0], title, f_head)
    y += 36
    draw.line([56, y, width - 56, y], fill=line_col, width=2)
    y += 22

    for sno, desc, qty, rate, amt, smudged in rows:
        if draw.textlength(desc, font=f_row) + 135 > qty_edge - 48:
            raise ValueError("Description exceeds the space reserved before quantity")
        baseline = y + f_row.getmetrics()[0]
        if smudged:
            draw.rectangle([60, y - 6, width - 60, y + 34], fill=(228, 224, 214), outline=(170, 164, 150), width=1)
            draw.text((74, y), sno, fill=(130, 130, 130), font=f_row)
            draw.text((135, y), desc, fill=(140, 135, 128), font=f_row)
            number(amount_edge, baseline, amt, f_number, (145, 140, 132))
        else:
            draw.text((74, y), sno, fill=ink, font=f_row)
            draw.text((135, y), desc, fill=ink, font=f_row)
            number(qty_edge, baseline, qty, f_number)
            number(rate_edge, baseline, rate, f_number)
            number(amount_edge, baseline, amt, f_number)
        y += 58
        draw.line([56, y - 16, width - 56, y - 16], fill=(224, 221, 214), width=1)

    y += 20
    draw.line([56, y, width - 56, y], fill=ink, width=2)
    y += 24

    # Reserve the widest formatted value plus a gutter, even for the bold final line.
    value_width = max(draw.textlength(val, font=f_final if big else f_amount)
                      for _, val, big in totals)
    label_edge = amount_edge - value_width - 48
    for label, val, is_big in totals:
        label_font = f_total if is_big else f_bold
        if draw.textlength(label, font=label_font) > label_edge - 64:
            raise ValueError("Total label exceeds the available column")
        if is_big:
            draw.line([64, y - 16, amount_edge, y - 16], fill=line_col, width=1)
        baseline = y + (24 if is_big else 18)
        draw.text((64, baseline), label, fill=ink, font=label_font, anchor="ls")
        number(amount_edge, baseline, val, f_final if is_big else f_amount)
        y += 48

    y += 28
    draw.line([56, y, width - 56, y], fill=line_col, width=1)
    y += 24
    draw.text((64, y), "Terms & Notes:", fill=ink, font=f_head)
    y += 32
    for term in terms:
        draw.text((64, y), f"- {term}", fill=muted, font=f_small)
        y += 28

    draw.text((width // 2, height - 88), "SYNTHETIC SAMPLE", anchor="mt",
              fill=muted, font=f_badge)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path


def build_all_samples() -> list[Path]:
    saved: list[Path] = []
    saved.append(
        _render_estimate(
            SAMPLES_ROOT / "synthetic_garage" / "image.png",
            header="SAMPLE MOTOR WORKS",
            subheader="ROUGH ESTIMATE / JOB CARD  (Sample #DEMO-001)",
            meta_line="Date: 24-12-2026    Vehicle: Hatchback (redacted)    GSTIN: Not Printed",
            rows=[
                ("1", "Clutch overhaul", "1", "8,500", "8,500", False),
                ("2", "Labour", "1", "3,200", "3,200", False),
                ("3", "Misc consumables", "-", "-", "2,400", False),
                ("4", "Clutch fitting", "1", "1,500", "1,500", False),
            ],
            totals=[
                ("Subtotal (INR)", "16,000.00", False),
                ("GST @ 18%", "2,880.00", False),
                ("Total Payable (INR)", "18,880.00", True),
            ],
            terms=[
                "Advance 50% required to start work.",
                "Delivery timeline: to be confirmed.",
                "Parts and labour charges are approximate.",
            ],
        )
    )
    saved.append(
        _render_estimate(
            SAMPLES_ROOT / "synthetic_landlord" / "image.png",
            header="MOVE-OUT DEPOSIT SETTLEMENT",
            subheader="2BHK APARTMENT EXIT DEDUCTION SHEET  (Sample #DEMO-002)",
            meta_line="City: Bengaluru (redacted)    Deposit Held: Rs. 1,50,000    GSTIN: Not Shown",
            rows=[
                ("1", "One month rent painting deduction", "1", "28,000", "28,000", False),
                ("2", "Deep cleaning lump sum", "-", "-", "5,500", False),
                ("3", "Geyser servicing", "1", "900", "900", False),
                ("4", "Geyser servicing", "1", "900", "900", False),
            ],
            totals=[
                ("Subtotal Deductions (INR)", "35,300.00", False),
                ("GST @ 18%", "6,354.00", False),
                ("Total Deducted (INR)", "41,654.00", True),
            ],
            terms=[
                "Standard flat painting deduction applied on exit.",
                "Balance deposit refunded after key handover.",
            ],
            paper_rgb=(247, 248, 252),
        )
    )
    saved.append(
        _render_estimate(
            SAMPLES_ROOT / "synthetic_contractor" / "image.png",
            header="SHARMA PAINTS & INTERIORS (SAMPLE)",
            subheader="KACCHA HOME PAINTING ESTIMATE  (Sample #DEMO-003)",
            meta_line="Date: 24-12-2026    Site: 2BHK Flat (redacted)    GSTIN: Not Printed",
            rows=[
                ("1", "2BHK Painting work lump sum", "-", "-", "24,000", False),
                ("2", "Wall putty bags", "4", "650", "2,900", False),
                ("3", "Waterproofing (incl. GST)", "1", "6,000", "6,000", False),
                ("4", "[smudged / torn ink line ???]", "?", "?", "???", True),
            ],
            totals=[
                ("Subtotal (INR)", "34,100.00", False),
                ("GST @ 18%", "6,138.00", False),
                ("Total Payable (INR)", "40,238.00", True),
            ],
            terms=[
                "60% advance before material delivery.",
                "Completion time approx. 1 week.",
            ],
            paper_rgb=(247, 249, 251),
        )
    )
    return saved


if __name__ == "__main__":
    paths = build_all_samples()
    for p in paths:
        print(f"Saved {p}")
