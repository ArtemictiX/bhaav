from __future__ import annotations

import io
import json
import math
import re
import time
import unicodedata
from typing import Any, Callable, get_args

import httpx
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

from app.cache import cache_get, cache_set, demo_cache_key
from app.config import get_settings
from app.numbers import parse_inr, parse_percent, parse_quantity
from app.sarvam.client import get_client, request_options
from app.schemas import ItemType, LineItem, Quote, QuoteTerms, TaxLine, TelemetryEvent, VendorType
from app.telemetry import make_event
from app.sectors import has_trade_signal

EXTRACT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {
            "type": "string",
            "description": "Type of document such as estimate, quote, job card, invoice, or bill.",
        },
        "vendor_type": {
            "type": "string",
            "enum": list(get_args(VendorType)),
            "description": "Use a specific sector only if the document identifies it. Use other for unclear or mixed bills. Do not guess shipment direction.",
        },
        "currency": {"type": "string", "description": "ISO currency of the charged amounts, MIXED if multiple, UNKNOWN if absent."},
        "language": {
            "type": "string",
            "description": "Primary language code or name if obvious (e.g. en-IN, hi-IN).",
        },
        "line_items": {
            "type": "array",
            "description": "All billed line items in order, including amount-only rows in cropped tables. Leave missing descriptions blank. Exclude summary totals, payments and balances. Do NOT include PII like customer/vendor names, phone numbers, addresses, vehicle numbers, or account numbers.",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "Line item description or charge name."},
                    "quantity": {"type": "string", "description": "Printed quantity if present, else empty."},
                    "unit": {"type": "string", "description": "Unit such as pcs, sq.ft, hours, or empty."},
                    "rate": {"type": "string", "description": "Only the printed net unit rate on the same unit, discount and tax basis as amount. Leave blank for MRP, pack versus piece ambiguity, free goods or pre-discount rates."},
                    "amount": {"type": "string", "description": "Printed line taxable value when separately shown, otherwise printed line amount. Empty if unreadable."},
                    "raw_text": {"type": "string", "description": "Short verbatim row text excluding any PII."},
                },
            },
        },
        "subtotal": {"type": "string", "description": "Printed subtotal before tax if present."},
        "tax_lines": {
            "type": "array",
            "description": "Explicitly printed tax rows such as CGST, SGST, IGST, or GST.",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Tax label such as GST, CGST, or SGST."},
                    "taxable_base": {"type": "string", "description": "Only the explicitly printed taxable amount for this line. Never calculate."},
                    "rate_percent": {"type": "string", "description": "Printed tax rate percentage such as 18 or 9."},
                    "amount": {"type": "string", "description": "Printed tax amount in INR."},
                },
            },
        },
        "discount": {"type": "string", "description": "Printed discount amount if present."},
        "total": {"type": "string", "description": "Final printed grand total or Total Bill Amount after rounding. Empty on continuation pages without a final total. Never use carry forward, running balances, pre-round figures, Amount Paid or Balance. Do not calculate."},
        "gstin_present": {
            "type": "boolean",
            "description": "True if a 15-char GSTIN is visibly printed on the bill, False if clearly absent. Never output the GSTIN string itself.",
        },
        "composition_declared": {
            "type": "boolean",
            "description": "True only if the bill explicitly states Composition Scheme / Composition Dealer / Bill of Supply.",
        },
        "warranty": {"type": "string", "description": "Printed warranty terms if present."},
        "timeline": {"type": "string", "description": "Printed completion timeline or delivery date if present."},
        "payment_terms": {"type": "string", "description": "Printed payment or advance terms if present."},
        "old_parts": {"type": "string", "description": "Printed note on returning replaced old parts if present."},
    },
}

_VALID_VENDORS = set(get_args(VendorType))

_FOREIGN_MONEY = re.compile(
    r"[$€£¥₩₽฿₱₫₺৳]|(?<![a-z])(?:USD|EUR|GBP|AED|SGD|JPY|CNY|RMB|HKD|CAD|AUD|NZD|"
    r"CHF|SAR|QAR|KWD|OMR|BHD|MYR|THB|BDT|PKR|LKR|NPR|KRW|ZAR|RUB|IDR|VND|PHP)(?![a-z])",
    re.I,
)


def _check_currency(payload: dict[str, Any]) -> None:
    currency = str(payload.get("currency") or "").strip().upper()
    trade = str(payload.get("vendor_type") or "").strip().lower() in {"import", "export"}
    signals = [str(payload.get("document_type") or "")]
    signals.extend(str(row.get("description") or "") for row in payload.get("line_items") or [] if isinstance(row, dict))
    trade = trade or has_trade_signal(signals)
    # Check before the INR parser can discard a conflicting marker on a single charge.
    values = [payload.get(k) for k in ("subtotal", "total", "discount")]
    for key in ("line_items", "tax_lines"):
        for row in payload.get(key) or []:
            if isinstance(row, dict):
                values.extend(row.get(k) for k in (
                    "currency", "description", "raw_text", "label", "rate", "amount", "taxable_base", "unit",
                ))
    if (currency not in {"", "INR", "₹", "RS", "RS.", "UNKNOWN"}
            or (trade and currency in {"", "UNKNOWN"})
            or any(_FOREIGN_MONEY.search(str(value)) for value in values if value)):
        raise RuntimeError("Check the billing currency. Enter only confirmed INR amounts in one ledger.")

_DISCOUNT_RE = re.compile(
    r"(?i)(?:\b(?:discount|rebate|concession|credit\s+note|refund|cashback|buyback|waiver)\b"
    r"|(?:^|\s)credit$"
    r"|\bless\s*:|\bless\s+(?:advance|deposit|discount|credit|old\s+part)\b"
    r"|\badvance\s+(?:paid|received|adjusted)\b"
    r"|\bexchange\s+credit\b|\bold\s+part\s+credit\b|\badjustment\s+credit\b)"
)


def infer_item_type(description: str, raw_text: str | None = None) -> ItemType:
    text = f"{description} {raw_text or ''}".lower()
    if re.fullmatch(r"(?:output\s+)?(?:[cis]?gst|vat|tax)(?:\s*(?:@|at)?\s*\d+(?:\.\d+)?\s*%?)?", description.strip(), re.I):
        return "tax"
    # A credit instrument or a refund processing fee is not a deduction.
    label = (description.strip() or (raw_text or "").strip()).casefold()
    if re.search(r"\b(?:no|without|before|excluding)\s+(?:discount|refund|credit|rebate|cashback|waiver|concession|buyback)\b", label):
        return "other"
    if re.search(r"\b(?:letter of credit|credit card|credit insurance|credit facility|credit period)\b", label):
        return "fee" if re.search(r"\b(?:fees?|charges?|commission)\b", label) else "other"
    if re.search(r"\b(?:refund|credit|discount|waiver|rebate|cashback|concession|buyback)\b.*\b(?:fees?|charges?|commission|processing)\b", label):
        return "fee"
    if _DISCOUNT_RE.search(label):
        return "discount"
    if any(k in text for k in ("labour", "labor", "mazdoori", "fitting", "installation", "service charge", "workmanship")):
        return "labour"
    if any(k in text for k in ("misc", "consumable", "sundries", "handling", "convenience", "packing", "fee")):
        return "fee"
    if any(
        k in text
        for k in (
            "clutch", "brake", "filter", "oil", "paint", "ply", "wire", "pipe",
            "cement", "tile", "part", "plate", "bearing", "belt", "material", "spare",
        )
    ):
        return "part"
    if description.strip():
        return "other"
    return "unknown"


def _valid_box(raw: Any) -> list[float] | None:
    if not isinstance(raw, list) or len(raw) != 4:
        return None
    if not all(type(v) in (float, int) and 0 <= v <= 1 for v in raw):
        return None
    x1, y1, x2, y2 = [round(float(v), 4) for v in raw]
    return [x1, y1, x2, y2] if x1 < x2 and y1 < y2 else None


def _extract_row_annotation(ann_entry: Any) -> tuple[float | None, list[float] | None]:
    """Parse Sarvam Document AI Extract per-row annotation for confidence and normalized bbox.

    Prefers tight per-field `bbox_norm` boxes over coarse table-wide `region_norm` boxes so
    a single line item never expands to cover the entire table.
    """
    if not isinstance(ann_entry, dict):
        return None, None

    confs: list[float] = []
    tight_boxes: list[list[float]] = []
    fallback_boxes: list[list[float]] = []

    def _visit(node: Any) -> None:
        if not isinstance(node, dict):
            return
        conf = node.get("confidence")
        if isinstance(conf, (int, float)) and not isinstance(conf, bool) and math.isfinite(conf):
            confs.append(max(0.0, min(1.0, float(conf))))
        sources = node.get("sources")
        if isinstance(sources, list):
            for src in sources:
                if not isinstance(src, dict):
                    continue
                if tight := _valid_box(src.get("bbox_norm")):
                    tight_boxes.append(tight)
                elif coarse := _valid_box(src.get("region_norm")):
                    fallback_boxes.append(coarse)

    if "confidence" in ann_entry or "sources" in ann_entry:
        _visit(ann_entry)
    for field in ("description", "amount", "rate", "quantity", "raw_text"):
        if field in ann_entry:
            _visit(ann_entry[field])

    confidence = round(min(confs), 3) if confs else None
    chosen = tight_boxes if tight_boxes else fallback_boxes
    bbox: list[float] | None = None
    if chosen:
        bbox = [
            round(min(b[0] for b in chosen), 4),
            round(min(b[1] for b in chosen), 4),
            round(max(b[2] for b in chosen), 4),
            round(max(b[3] for b in chosen), 4),
        ]
    return confidence, bbox


_PII_KEYS = {"gstin", "gst_number", "gst_no", "phone", "phone_number", "mobile", "email", "address", "customer_name", "vendor_name", "vehicle_number", "account_number"}
_GSTIN_VALUE_RE = re.compile(
    r"(?<![0-9A-Z])[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z](?![0-9A-Z])",
    re.IGNORECASE | re.ASCII,
)
_PRIVATE_KEYS = {key.replace("_", "") for key in _PII_KEYS} | {
    "gstinumber", "gstinnumber", "gstinno", "mobilenumber", "emailaddress",
    "bankaccountnumber", "registrationnumber", "vehicleno", "billingaddress",
    "shippingaddress", "customerphone", "vendorphone", "upiid", "pan", "aadhaar",
    "patientname", "patientid", "uhid", "mrn", "diagnosis", "clinicalnotes", "policynumber",
    "insuranceid", "claimnumber", "shipmentid", "containernumber", "billoflading", "airwaybill",
}
_RTO_PREFIXES = (
    "AN|AP|AR|AS|BR|CG|CH|DD|DL|DN|GA|GJ|HP|HR|JH|JK|KA|KL|LA|LD|"
    "MH|ML|MN|MP|MZ|NL|OD|OR|PB|PY|RJ|SK|TG|TN|TR|TS|UK|UP|WB|BH"
)
_CONTACT = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+|(?<!\w)(?:\+91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\w)"
    r"|\b\d{2}[ -]?BH[ -]?\d{4}[ -]?[A-Z]{2}\b"
    rf"|\b(?:{_RTO_PREFIXES})[ -]?\d{{2}}[ -]?[A-Z]{{1,3}}[ -]?\d{{4}}\b",
    re.I | re.ASCII,
)
_NUMERIC_FIELDS = {"quantity", "rate", "amount", "subtotal", "total", "discount", "taxable_base", "rate_percent"}


def strip_pii_fields(obj: Any, *, field: str = "") -> Any:
    """Defense in depth for provider output. Inputs still require visual redaction."""
    if isinstance(obj, dict):
        return {
            k: strip_pii_fields(v, field=str(k))
            for k, v in obj.items()
            if re.sub(r"[^a-z0-9]", "", str(k).lower()) not in _PRIVATE_KEYS
        }
    if isinstance(obj, list):
        return [strip_pii_fields(v) for v in obj]
    if isinstance(obj, str):
        cleaned = _GSTIN_VALUE_RE.sub("[REDACTED_GSTIN]", obj)
        if field in _NUMERIC_FIELDS and re.fullmatch(r"[\d.,% ₹+-]+", cleaned):
            return cleaned
        return _CONTACT.sub("[REDACTED]", cleaned)
    return obj


def normalize_extracted_payload(
    payload: dict[str, Any],
    annotations: dict[str, Any] | None = None,
) -> Quote:
    """Convert raw Sarvam Vision Extract JSON + annotations into a validated Quote (boolean-only GSTIN)."""
    raw_gstin_present = payload.get("gstin_present")
    if not isinstance(raw_gstin_present, bool):
        stray_gstin = payload.get("gstin")
        raw_gstin_present = True if (isinstance(stray_gstin, str) and stray_gstin.strip()) else None

    _check_currency(payload)
    payload = strip_pii_fields(payload)
    vendor_raw = str(payload.get("vendor_type") or "other").lower().strip()
    vendor_type: VendorType = vendor_raw if vendor_raw in _VALID_VENDORS and vendor_raw != "general" else "other"  # type: ignore[assignment]
    ann_rows = annotations.get("line_items") if isinstance(annotations, dict) else None

    line_items: list[LineItem] = []
    for idx, raw in enumerate(payload.get("line_items") or [], start=1):
        if not isinstance(raw, dict):
            continue
        desc = str(raw.get("description") or "").strip()
        raw_text = str(raw.get("raw_text") or "").strip() or None
        qty = parse_quantity(raw.get("quantity"))
        rate = parse_inr(raw.get("rate"))
        amt = parse_inr(raw.get("amount"))
        unit = str(raw.get("unit")).strip() if raw.get("unit") not in (None, "") else None
        item_type = infer_item_type(desc, raw_text)
        # Preserve OCR signed figures, but require review before trusting negative non-discount charges.
        ambiguous_negative = (
            (item_type == "discount" and qty is not None and qty < 0)
            or (item_type != "discount" and any(v is not None and v < 0 for v in (amt, rate, qty)))
        )
        # A dimension alone may be the surviving suffix of a dropped Indic name.
        # Keep the amount and source text editable rather than guessing a product.
        dim_match = re.fullmatch(
            r"(\d+(?:\.\d+)?)\s*(mm|cm|ml|kg|mg|km|gm|g|ltr|l|mtr|ft|inch|in|ton|watt|w)",
            desc,
            re.I,
        )
        missing_name = False
        if dim_match and raw_text:
            raw_dim = re.search(
                rf"(?<![0-9A-Za-z]){re.escape(dim_match.group(1))}\s*{re.escape(dim_match.group(2))}(?![A-Za-z])",
                raw_text,
                re.I,
            )
            if raw_dim:
                prefix = raw_text[: raw_dim.start()]
                indic_letters = sum(
                    1
                    for ch in prefix
                    if 0x0900 <= ord(ch) <= 0x0D7F and unicodedata.category(ch).startswith("L")
                )
                if indic_letters >= 2:
                    missing_name = True
        readable = bool(desc) and (amt is not None or rate is not None) and not (ambiguous_negative or missing_name)
        ann_entry = ann_rows[idx - 1] if isinstance(ann_rows, list) and (idx - 1) < len(ann_rows) else None
        conf, bbox = _extract_row_annotation(ann_entry)
        line_items.append(
            LineItem(
                id=f"r{idx}",
                description=desc,
                quantity=qty,
                unit=unit,
                rate=rate,
                amount=amt,
                item_type=item_type,
                raw_text=raw_text or (desc if not readable else None),
                readable=readable,
                confidence=conf,
                bbox_norm=bbox,
            )
        )

    tax_lines: list[TaxLine] = []
    for raw_tax in payload.get("tax_lines") or []:
        if not isinstance(raw_tax, dict):
            continue
        label = str(raw_tax.get("label") or "Tax").strip()
        tax_lines.append(
            TaxLine(
                label=label,
                taxable_base=parse_inr(raw_tax.get("taxable_base")),
                rate_percent=parse_percent(raw_tax.get("rate_percent")),
                amount=parse_inr(raw_tax.get("amount")),
            )
        )

    return Quote(
        document_type=str(payload.get("document_type") or "estimate").strip(),
        vendor_type=vendor_type,
        line_items=line_items,
        subtotal_stated=parse_inr(payload.get("subtotal")),
        tax_lines=tax_lines,
        discount=parse_inr(payload.get("discount")),
        total_stated=parse_inr(payload.get("total")),
        gstin_present=raw_gstin_present,
        composition_declared=payload.get("composition_declared") if isinstance(payload.get("composition_declared"), bool) else None,
        terms=QuoteTerms(
            warranty=str(payload.get("warranty")).strip() if payload.get("warranty") else None,
            timeline=str(payload.get("timeline")).strip() if payload.get("timeline") else None,
            payment=str(payload.get("payment_terms")).strip() if payload.get("payment_terms") else None,
            old_parts=str(payload.get("old_parts")).strip() if payload.get("old_parts") else None,
        ),
        language=str(payload.get("language")).strip() if payload.get("language") else None,
    )


MAX_PDF_PAGES = 20


class PDFPageCountError(ValueError):
    """The upload cannot be safely priced before submission."""


def count_pdf_pages(data: bytes) -> int:
    from pypdf import PdfReader
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NumberObject

    error = "Cannot verify PDF pages. Upload an unencrypted PDF of up to 20 pages or individual images."
    if (not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF")
            or re.search(rb"/(?:ObjStm|Encrypt|XRefStm)\b", data)):
        raise PDFPageCountError(error)
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or reader.xref_objStm or "/Prev" in reader.trailer:
            raise PDFPageCountError(error)
        catalog = reader.trailer["/Root"]
        if catalog.get("/Type") != "/Catalog":
            raise PDFPageCountError(error)
        seen = set()

        def walk(ref, parent=None, depth=0):
            if not isinstance(ref, IndirectObject) or ref in seen or len(seen) >= 64 or depth > 10:
                raise PDFPageCountError(error)
            seen.add(ref)
            node = ref.get_object()
            if not isinstance(node, DictionaryObject) or node.get("/Parent") != parent:
                raise PDFPageCountError(error)
            if node.get("/Type") == "/Page" and depth and "/Kids" not in node:
                return 1
            count, kids = node.get("/Count"), node.get("/Kids")
            if (node.get("/Type") != "/Pages" or not isinstance(count, NumberObject)
                    or not 1 <= count <= MAX_PDF_PAGES or not isinstance(kids, ArrayObject)
                    or not 1 <= len(kids) <= count):
                raise PDFPageCountError(error)
            if sum(walk(kid, ref, depth+1) for kid in kids) != count:
                raise PDFPageCountError(error)
            return int(count)

        return walk(catalog.raw_get("/Pages"))
    except Exception:
        raise PDFPageCountError(error) from None


def verified_upload_pages(data: bytes, mime: str) -> int:
    """Gate both HTTP preflight and direct extraction on the actual content."""
    if mime == "application/pdf":
        try:
            return count_pdf_pages(data)
        except PDFPageCountError as exc:
            raise HTTPException(422, str(exc)) from None
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as im:
            if (Image.MIME.get(im.format) != mime or getattr(im, "n_frames", 1) != 1
                    or im.width * im.height > 25_000_000):
                raise ValueError
            im.verify()
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as im:
            im.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, OverflowError):
        raise HTTPException(422, "Upload a valid single image matching the selected file type.") from None
    return 1


def _prepare_extract_image(data: bytes, mime: str) -> tuple[bytes, str]:
    """Enlarge tiny raster crops before the single submission. Preserve normalized row positions."""
    if mime not in {"image/png", "image/jpeg", "image/webp"}:
        return data, mime
    try:
        with Image.open(io.BytesIO(data)) as src:
            longest = max(src.size)
            if longest >= 800 or getattr(src, "is_animated", False):
                return data, mime
            factor = min(6, math.ceil(800 / longest))
            upright = ImageOps.exif_transpose(src).convert("RGBA")
            white = Image.new("RGB", upright.size, "white")
            white.paste(upright, mask=upright.getchannel("A"))
            scaled = white.resize((white.width * factor, white.height * factor), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            scaled.save(out, "PNG")
            return out.getvalue(), "image/png"
    except (UnidentifiedImageError, OSError, ValueError):
        return data, mime


def run_extract(
    image_bytes: bytes,
    filename: str,
    mime_type: str,
    *,
    sample_id: str | None = None,
    events: list[TelemetryEvent] | None = None,
    check_connected: Callable[[], None] | None = None,
) -> Quote:
    settings = get_settings()

    if settings.bhaav_mode == "fixture" or (sample_id is not None and not settings.key_configured):
        if sample_id is not None:
            fx = settings.samples_dir / sample_id / "extract.json"
            if fx.exists():
                raw = json.loads(fx.read_text(encoding="utf-8"))
                if events is not None:
                    events.append(
                        make_event(
                            "Document AI",
                            "sarvam-vision",
                            0,
                            source="fixture",
                            pages=1,
                            note="preloaded sample",
                        )
                    )
                # Accept either already-normalized Quote JSON or raw extract result JSON
                if "line_items" in raw and raw.get("subtotal_stated") is not None:
                    return Quote.model_validate(raw)
                return normalize_extracted_payload(raw)
        raise RuntimeError(
            "BHAAV_MODE=fixture cannot extract new uploads. Set SARVAM_API_KEY in backend/.env "
            "and BHAAV_MODE=live, or pick a preloaded sample."
        )

    verified_pages = verified_upload_pages(image_bytes, mime_type)

    cache_key = demo_cache_key(image_bytes, sample_id, "sarvam-vision", f"extract_{settings.extract_mode}_v2")
    cached = cache_get(cache_key) if cache_key else None
    if cached is not None:
        if events is not None:
            events.append(make_event("Document AI", "sarvam-vision", 0, source="cache", pages=verified_pages, mode=settings.extract_mode))
        if isinstance(cached, dict) and "result" in cached:
            quote = normalize_extracted_payload(cached["result"], annotations=cached.get("annotations"))
        else:
            quote = normalize_extracted_payload(cached)
        return quote.model_copy(update={"ocr_review": "pending"})

    image_bytes, mime_type = _prepare_extract_image(image_bytes, mime_type)
    client = get_client()
    t0 = time.perf_counter()
    try:
        # Leave model omitted per sarvamai SDK spec (default sarvam-vision-v1; passing "sarvam-vision" returns 400 MODEL_INVALID).
        if check_connected:
            check_connected()
        job = client.doc_ai.extract(
            request_options=request_options(operation="extract", mode=settings.extract_mode, pages=verified_pages),
            file=[("document." + mime_type.split("/")[-1], image_bytes, mime_type)],
            schema=json.dumps(EXTRACT_SCHEMA),
            output_format="json",
            mode=settings.extract_mode,
            instructions=(
                "Extract billing charges, taxes, totals, terms and currency only. Exclude diagnoses, "
                "patient details, clinical notes, policy and shipment identifiers. "
                "A cropped Amount column is valid. Preserve each unlabeled charge with an empty description. "
                "Read Total Bill Amount separately from Amount Paid and Balance. Never infer missing numbers. "
                "Leave overwritten or crossed-out figures empty. Preserve printed credit signs and paise. "
                "Set gstin_present as a boolean only. Do NOT extract GSTIN strings, personal names, "
                "phone numbers, addresses, vehicle numbers, or bank/account numbers."
            ),
        )

        poll_intervals = (0.35, 0.6, 1.0, 1.5)
        deadline = time.perf_counter() + 180

        def read_options() -> dict:
            if check_connected:
                check_connected()
            options = request_options(submission=False)
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("Document polling deadline reached")
            options["timeout_in_seconds"] = min(options["timeout_in_seconds"], remaining)
            return options

        status_resp = None
        poll_idx = 0
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise TimeoutError("Document polling deadline reached")
            wait_s = poll_intervals[min(poll_idx, len(poll_intervals) - 1)]
            poll_idx += 1
            time.sleep(min(wait_s, remaining))
            if time.perf_counter() >= deadline:
                raise TimeoutError("Document polling deadline reached")
            status_resp = client.doc_ai.get_status(
                job.job_id, run_id=job.run_id, request_options=read_options()
            )
            if status_resp.status in {"completed", "partially_completed", "failed", "rejected"}:
                break

        if status_resp is None or status_resp.status not in {"completed", "partially_completed"}:
            reason = status_resp.status if status_resp else "timeout"
            raise RuntimeError(f"Sarvam Document AI Extract did not complete (status={reason}).")

        results = client.doc_ai.get_results(
            job.job_id, run_id=job.run_id, format="json", request_options=read_options()
        )
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Document processing timed out. You can enter the rows manually.") from None
    except (RuntimeError, HTTPException):
        raise
    except Exception as exc:
        code = None
        body = getattr(exc, "body", None)
        if isinstance(body, dict):
            code = body.get("code") or body.get("title")
        status_code = getattr(exc, "status_code", None)
        suffix = f" ({status_code} {code})" if status_code and code else f" ({type(exc).__name__})"
        raise RuntimeError(f"Sarvam Document AI Extract failed{suffix}. You can retry or enter rows manually.") from exc
    ms = int((time.perf_counter() - t0) * 1000)
    raw_result: dict[str, Any] = getattr(results, "result", None) or {}
    if isinstance(raw_result, dict) and not isinstance(raw_result.get("gstin_present"), bool):
        stray_gstin = raw_result.get("gstin")
        if isinstance(stray_gstin, str) and stray_gstin.strip():
            raw_result = {**raw_result, "gstin_present": True}
    _check_currency(raw_result)
    sanitized_result: dict[str, Any] = strip_pii_fields(raw_result)
    raw_annotations: dict[str, Any] | None = getattr(results, "annotations", None)
    if hasattr(raw_annotations, "model_dump"):
        raw_annotations = raw_annotations.model_dump()
    sanitized_annotations: dict[str, Any] | None = strip_pii_fields(raw_annotations) if raw_annotations is not None else None
    pages = getattr(getattr(results, "usage", None), "pages_succeeded", None) or 1

    if cache_key:
        cache_set(cache_key, {"result": sanitized_result, "annotations": sanitized_annotations})
    if events is not None:
        events.append(
            make_event(
                "Document AI",
                "sarvam-vision",
                ms,
                source="live",
                pages=pages,
                mode=settings.extract_mode,
                note=f"mode={settings.extract_mode}, status={status_resp.status}",
            )
        )
    quote = normalize_extracted_payload(sanitized_result, annotations=sanitized_annotations)
    return quote.model_copy(update={"ocr_review": "pending"})
