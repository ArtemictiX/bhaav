"""Offline checks. No network, OCR, or writes to the input directory."""
import hashlib
import io
import json
from pathlib import Path

from PIL import Image

from app.cache import demo_cache_key
from app.config import BACKEND_DIR
from app.sarvam.extract import EXTRACT_SCHEMA, normalize_extracted_payload, strip_pii_fields


def preflight() -> None:
    """Exercise production filters with synthetic canaries. Never print payloads."""
    canaries = ["29abcde1234f1zx", "demo@example.invalid", "+91 98765 43210", "KA 01 ZZ 0000"]
    payload = {
        "gstin_present": True,
        "line_items": [{"description": "Service " + " / ".join(canaries), "amount": "120"}],
        "annotations": [{"Bank Account Number": "private-marker", "customerName": "private-marker"}],
    }
    cleaned = strip_pii_fields(payload)
    quote = normalize_extracted_payload(payload)
    serialized = json.dumps(cleaned) + quote.model_dump_json()
    if any(token in serialized for token in [*canaries, "private-marker"]):
        raise ValueError("synthetic identifier survived")
    props = EXTRACT_SCHEMA["properties"]
    if "gstin" in props or "gstin_present" not in props or quote.gstin_present is not True:
        raise ValueError("unexpected identifier contract")
    for sample in (None, "synthetic_garage"):
        if demo_cache_key(b"private-marker", sample, "sarvam-vision", "extract_basic_v1") is not None:
            raise ValueError("upload cache isolation failed")
    ignored = (BACKEND_DIR.parent / ".gitignore").read_text(encoding="utf8").splitlines()
    if not {"backend/.env", "backend/.cache/", "backend/fixtures/raw/"} <= set(ignored):
        raise ValueError("missing private path exclusion")


def verify_png(path: Path) -> str:
    """Only flat, single-image, metadata-free RGB PNGs are eligible for the benchmark."""
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 8 * 1024**2:
        raise ValueError("invalid input file")
    data = path.read_bytes()
    offset = 8
    while offset < len(data):
        kind = data[offset + 4:offset + 8]
        if kind not in {b"IHDR", b"IDAT", b"IEND"}:
            raise ValueError("unexpected PNG chunk")
        offset += 12 + int.from_bytes(data[offset:offset + 4], "big")
        if kind == b"IEND":
            break
    if offset != len(data) or data[-12:-4] != b"\0\0\0\0IEND":
        raise ValueError("invalid PNG end")
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        if image.mode != "RGB" or image.width * image.height > 16_000_000:
            raise ValueError("unsupported image")
        image.verify()
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        image.load()
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    try:
        preflight()
    except (ValueError, OSError):
        raise SystemExit("BLOCKED: inspect canary, cache isolation and local exclusions.")
    print("PASS: synthetic filters, schema, upload cache isolation and exclusions. No document reviewed.")
