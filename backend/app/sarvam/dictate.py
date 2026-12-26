"""Sarvam Dictate integration for spoken line-item entry into the editable ledger.

Always returns draft rows for explicit user confirmation — never silently modifies totals.
"""
from __future__ import annotations

import re
import time
from decimal import Decimal

import httpx
from fastapi import HTTPException

from app.config import get_settings
from app.numbers import normalize_indic_digits, parse_inr, quantize_inr
from app.sarvam.client import get_client, request_options
from app.sarvam.extract import strip_pii_fields
from app.schemas import DictateItemsResponse, DictatedItem, TelemetryEvent
from app.telemetry import make_event

MAX_DICTATED_ITEMS = 20

# Split clauses on commas followed by whitespace (preserving Indian comma-grouped numbers like 1,200),
# semicolons, newlines, or English/Hindi conjunctions.
_CLAUSE_SPLIT_RE = re.compile(
    r"(?:,\s+|;\s*|\n+|\s+(?:and|aur|और)\s+)",
    re.IGNORECASE,
)

# Match a standalone rupee/numeric figure inside a clause (optionally prefixed/suffixed with currency unit).
_AMOUNT_TOKEN_RE = re.compile(
    r"(?i)(?:₹|rs\.?|inr|rupees?|रुपये|रुपए|रु\.)?\s*"
    r"([-+]?\d[\d,]*(?:\.\d{1,2})?)"
    r"\s*(?:₹|rs\.?|inr|rupees?|रुपये|रुपए|रु\.)?"
)

_TRAILING_UNIT_NOISE_RE = re.compile(
    r"(?i)(?:\b(?:rs|inr|rupees?|for|ka|ke|ki|of|at)\b|₹|रुपये|रुपए|रु\.|का|के|की|[:\-–—])+$"
)
_LEADING_NOISE_RE = re.compile(r"^(?:[\d]+[.)]\s*|[-•*:]\s*)+")

_DICTATE_VOCABULARY: list[str] = [
    "clutch overhaul",
    "clutch fitting",
    "misc consumables",
    "engine oil",
    "labour",
    "GST",
    "GSTIN",
    "room charges",
    "consultation fee",
    "putty",
    "emulsion",
    "visit fee",
    "demurrage",
    "handling charges",
]

DEFAULT_FIXTURE_SAMPLE = "Clutch cable 1,200, engine oil 1,850, misc consumables 600"


def parse_dictated_lines(text: str) -> list[DictatedItem]:
    """Deterministically parse dictated billing clauses into draft rows requiring user confirmation."""
    sanitized = str(strip_pii_fields(text or "")).strip()
    if not sanitized:
        return []
    normalized = normalize_indic_digits(sanitized)
    raw_clauses = [c.strip(" .") for c in _CLAUSE_SPLIT_RE.split(normalized) if c and c.strip(" .")]
    items: list[DictatedItem] = []

    for clause in raw_clauses[:MAX_DICTATED_ITEMS]:
        matches = list(_AMOUNT_TOKEN_RE.finditer(clause))
        amount: Decimal | None = None
        needs_review = False
        desc = clause

        if matches:
            # Prefer the last numeric token in a spoken clause ("2 brake pads 1,200" -> 1,200).
            chosen = matches[-1]
            raw_num = chosen.group(1)
            parsed = parse_inr(raw_num)
            if parsed is not None and parsed >= 0:
                amount = quantize_inr(parsed)
            else:
                amount = None
                needs_review = True
            desc = (clause[: chosen.start()] + " " + clause[chosen.end() :]).strip()
        else:
            needs_review = True

        desc = _LEADING_NOISE_RE.sub("", desc).strip()
        desc = _TRAILING_UNIT_NOISE_RE.sub("", desc).strip(" ,.-:")
        desc = re.sub(r"\s+", " ", desc).strip()
        if not desc:
            needs_review = True

        items.append(
            DictatedItem(
                description=desc,
                amount=amount,
                needs_review=needs_review,
                raw_clause=clause,
            )
        )
    return items


def dictate_line_items(
    audio_bytes: bytes | None,
    filename: str,
    mime_type: str,
    *,
    sample_text: str | None = None,
    lang: str | None = None,
) -> DictateItemsResponse:
    """Transcribe spoken line items with Sarvam Dictate (live) or parse sample text (fixture)."""
    settings = get_settings()
    events: list[TelemetryEvent] = []

    if sample_text is not None and (audio_bytes is None or settings.bhaav_mode == "fixture" or not settings.key_configured):
        cleaned = str(strip_pii_fields(sample_text)).strip()
        items = parse_dictated_lines(cleaned)
        events.append(
            make_event(
                "Sarvam Dictate",
                "dictate",
                0,
                source="fixture",
                note="deterministic spoken-entry sample preview",
            )
        )
        return DictateItemsResponse(
            transcript=cleaned,
            cleaned_text=cleaned,
            language_code=lang or "en-IN",
            items=items,
            source="fixture",
            telemetry=events,
        )

    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        events.append(
            make_event(
                "Sarvam Dictate",
                "dictate",
                0,
                source="fixture",
                note="live voice dictation requires Live Sarvam mode",
            )
        )
        return DictateItemsResponse(
            transcript="",
            cleaned_text="",
            language_code=lang or "en-IN",
            items=[],
            source="fixture",
            telemetry=events,
        )

    if not audio_bytes:
        raise ValueError("Provide a short audio clip or sample text.")

    t0 = time.perf_counter()
    try:
        client = get_client()
        kwargs: dict = {
            "file": (filename, audio_bytes, mime_type),
            "mode": "codemix",
            "vocabulary": {"terms": _DICTATE_VOCABULARY},
            "request_options": request_options(),
        }
        if lang and lang != "unknown":
            kwargs["language_code"] = lang
        resp = client.dictate.transcribe(**kwargs)
        ms = int((time.perf_counter() - t0) * 1000)
        raw_transcript = str(strip_pii_fields(getattr(resp, "transcript", "") or "")).strip()
        cleaned_text = str(strip_pii_fields(getattr(resp, "text", "") or raw_transcript)).strip()
        degraded = getattr(resp, "degraded", None)
        model_used = str(getattr(resp, "model", None) or "dictate")
        detected_lang = getattr(resp, "language_code", None) or lang
        items = parse_dictated_lines(cleaned_text or raw_transcript)
        events.append(
            make_event(
                "Sarvam Dictate",
                model_used,
                ms,
                source="live",
                note=f"degraded={degraded}" if degraded else f"rows={len(items)}",
            )
        )
        return DictateItemsResponse(
            transcript=raw_transcript,
            cleaned_text=cleaned_text,
            language_code=detected_lang,
            items=items,
            degraded=str(degraded) if degraded else None,
            source="live",
            telemetry=events,
        )
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        ms = int((time.perf_counter() - t0) * 1000)
        events.append(
            make_event(
                "Sarvam Dictate",
                "dictate",
                ms,
                source="abstain",
                note="daily provider budget reached",
            )
        )
        return DictateItemsResponse(
            transcript="",
            cleaned_text="",
            language_code=lang,
            items=[],
            source="abstain",
            telemetry=events,
        )
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Voice dictation timed out. You can type the rows directly.") from None
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        events.append(
            make_event(
                "Sarvam Dictate",
                "dictate",
                ms,
                source="abstain",
                note=f"dictate failed ({type(exc).__name__})",
            )
        )
        return DictateItemsResponse(
            transcript="",
            cleaned_text="",
            language_code=lang,
            items=[],
            source="abstain",
            telemetry=events,
        )
