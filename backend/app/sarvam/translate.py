from __future__ import annotations

from collections import Counter
import re
import time
from typing import Literal

from fastapi import HTTPException

from app.config import get_settings
from app.numbers import extract_currency_amounts
from app.sarvam.client import get_client, request_options
from app.schemas import TelemetryEvent
from app.telemetry import make_event

# All 10 Indian languages + English natively supported by both Mayura/Sarvam Translate and Bulbul v4 Flash
SupportedLangCode = Literal[
    "en-IN",
    "hi-IN",
    "bn-IN",
    "ta-IN",
    "te-IN",
    "mr-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "od-IN",
]

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "hi-IN", "name": "Hindi", "native": "हिंदी"},
    {"code": "bn-IN", "name": "Bengali", "native": "বাংলা"},
    {"code": "ta-IN", "name": "Tamil", "native": "தமிழ்"},
    {"code": "te-IN", "name": "Telugu", "native": "తెలుగు"},
    {"code": "mr-IN", "name": "Marathi", "native": "मराठी"},
    {"code": "gu-IN", "name": "Gujarati", "native": "ગુજરાતી"},
    {"code": "kn-IN", "name": "Kannada", "native": "ಕನ್ನಡ"},
    {"code": "ml-IN", "name": "Malayalam", "native": "മലയാളം"},
    {"code": "pa-IN", "name": "Punjabi", "native": "ਪੰਜਾਬੀ"},
    {"code": "od-IN", "name": "Odia", "native": "ଓଡ଼ିଆ"},
    {"code": "en-IN", "name": "English", "native": "English"},
]

LANGUAGE_NATIVE_NAMES: dict[str, str] = {entry["code"]: entry["native"] for entry in SUPPORTED_LANGUAGES}


def translate_text(
    text: str,
    target_lang: SupportedLangCode,
    *,
    source_lang: SupportedLangCode = "en-IN",
    spoken_verdict: bool = False,
    mode: Literal["formal", "modern-colloquial"] = "formal",
    events: list[TelemetryEvent] | None = None,
) -> tuple[str, str]:
    """Translate verified text via Sarvam Mayura v1 with strict deterministic rupee preservation.

    Returns (translated_text, source_tag). Never writes user text to disk cache.
    If live translation is unavailable or alters any rupee amount, falls back cleanly to `text` at ₹0 extra cost.
    """
    cleaned = text.strip()
    if not cleaned or target_lang == source_lang:
        return cleaned, "deterministic"

    settings = get_settings()
    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        if events is not None:
            events.append(
                make_event(
                    "Mayura Translate",
                    settings.translate_model,
                    0,
                    source="fixture",
                    note=f"fixture mode: {source_lang}->{target_lang} requires Live Sarvam",
                )
            )
        return cleaned, "fixture"

    t0 = time.perf_counter()
    try:
        if len(cleaned) > 1800:
            raise ValueError("Translation would truncate the verified text")
        expected_amounts = extract_currency_amounts(cleaned, strict=True)
        # Symbol-only Punjabi drafts lost a figure, and Tamil split trailing paise.
        # Expand the input once, then validate against the original monetary values.
        payload = cleaned
        if source_lang == "en-IN" and (spoken_verdict or target_lang in {"pa-IN", "ta-IN"}):
            payload = re.sub(
                r"(-?)₹(-?\d+(?:,\d+)*(?:\.\d+)?)",
                lambda m: f"{m[1]}{m[2] if spoken_verdict else m[2].removesuffix('.00')} rupees",
                cleaned,
            )
            if len(payload) > 1800 or extract_currency_amounts(payload, strict=True) != expected_amounts:
                raise ValueError("Unsafe currency expansion")
        client = get_client()
        kwargs = dict(
            input=payload,
            source_language_code=source_lang,
            target_language_code=target_lang,
            model=settings.translate_model,
            numerals_format="international",
        )
        if settings.translate_model == "mayura:v1":
            # Use formal + fully-native so English finance nouns ("bill", "error") translate
            # cleanly into native script for Bulbul v4 Flash instead of staying in Latin script.
            kwargs["mode"] = mode
            kwargs["output_script"] = "fully-native"
        else:
            kwargs["mode"] = "formal"

        resp = client.text.translate(
            **kwargs,
            request_options=request_options(
                operation="translate",
                mode=settings.translate_model,
                chars=max(1, len(text)),
            ),
        )  # type: ignore[arg-type]
        ms = int((time.perf_counter() - t0) * 1000)
        translated = (getattr(resp, "translated_text", None) or "").strip()
        if not translated:
            raise ValueError("Empty translation returned")
        if expected_amounts and re.search(r"\d(?:\.\s+|\s+\.\s*)\d{2}(?!\d)", translated):
            raise ValueError("Ambiguous split decimal in translation")

        # Deterministic numeric guard: every verified rupee figure must be preserved with exact multiplicity
        # (multiset comparison allows natural SOV clause reordering across Indian languages).
        translated_amounts = extract_currency_amounts(translated, strict=True)
        if Counter(translated_amounts) != Counter(expected_amounts):
            if events is not None:
                events.append(
                    make_event(
                        "Mayura Translate",
                        settings.translate_model,
                        ms,
                        source="abstain",
                        chars=len(payload),
                        note="rejected translation that altered rupee amounts; kept verified source",
                    )
                )
            return cleaned, "abstain"

        if events is not None:
            events.append(
                make_event(
                    "Mayura Translate",
                    settings.translate_model,
                    ms,
                    source="live",
                    chars=len(payload),
                    note=f"{source_lang}->{target_lang}",
                )
            )
        return translated, "live"
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "Mayura Translate",
                    settings.translate_model,
                    ms,
                    source="abstain",
                    note="daily provider budget reached; kept verified source",
                )
            )
        return cleaned, "abstain"
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "Mayura Translate",
                    settings.translate_model,
                    ms,
                    source="abstain",
                    note=f"translate failed ({type(exc).__name__}); kept verified source",
                )
            )
        return cleaned, "abstain"
