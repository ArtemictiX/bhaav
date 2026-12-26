import io
from decimal import Decimal

from PIL import Image

from app.math_engine import audit_math
from app.sarvam.extract import _prepare_extract_image, normalize_extracted_payload


def test_summary_crop_keeps_aspect_and_flattens_transparency():
    buf = io.BytesIO()
    src = Image.new("RGBA", (160, 192), (0, 0, 0, 0))
    src.paste("black", (0, 0, 80, 96))
    src.save(buf, "PNG")
    enlarged, mime = _prepare_extract_image(buf.getvalue(), "image/png")
    result = Image.open(io.BytesIO(enlarged))
    assert mime == "image/png" and result.size == (800, 960)
    assert result.getpixel((750, 900)) == (255, 255, 255)
    assert result.getpixel((100, 100)) == (0, 0, 0)
    assert _prepare_extract_image(enlarged, mime) == (enlarged, mime)


def test_amount_only_summary_does_not_invent_charges_or_count_balance():
    q = normalize_extracted_payload({
        "line_items": [{"amount": value} for value in ["1650", "1000", "1000"]],
        "total": "3,650.00", "amount_paid": "0", "balance": "3650",
    })
    assert q.total_stated == Decimal(3650)
    assert [r.amount for r in q.line_items] == [1650, 1000, 1000]
    assert all(not r.readable and not r.description for r in q.line_items)
    findings, status = audit_math(q)
    assert status == "inconclusive"
    assert not any(f.severity == "red" for f in findings)
