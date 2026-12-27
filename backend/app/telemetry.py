from __future__ import annotations

from app.pricing import (
    CLEF_PAISE_PER_1M_INPUT,
    DIGITIZE_PAISE_PER_PAGE,
    EXTRACT_PAISE_PER_PAGE,
    PRISM_PAISE_PER_1M_INPUT,
    STT_PAISE_PER_MIN,
    TRANSLATE_PAISE_PER_1K_CHARS,
    TTS_PAISE_PER_1K_CHARS,
)
from app.schemas import TelemetryEvent

# Verified rates from Indus dashboard & observed billing (INR)
PRISM_INR_PER_1M_INPUT = PRISM_PAISE_PER_1M_INPUT / 100.0
CLEF_INR_PER_1M_INPUT = CLEF_PAISE_PER_1M_INPUT / 100.0
VISION_EXTRACT_BASIC_INR_PER_PAGE = EXTRACT_PAISE_PER_PAGE["basic"] / 100.0
VISION_EXTRACT_ADVANCED_INR_PER_PAGE = EXTRACT_PAISE_PER_PAGE["advanced"] / 100.0
VISION_EXTRACT_INR_PER_PAGE = VISION_EXTRACT_BASIC_INR_PER_PAGE
VISION_DIGITISE_INR_PER_PAGE = DIGITIZE_PAISE_PER_PAGE / 100.0
BULBUL_V4_FLASH_INR_PER_1K_CHARS = TTS_PAISE_PER_1K_CHARS["bulbul:v4-flash"] / 100.0
BULBUL_V3_INR_PER_1K_CHARS = TTS_PAISE_PER_1K_CHARS["bulbul:v3"] / 100.0
MAYURA_INR_PER_1K_CHARS = TRANSLATE_PAISE_PER_1K_CHARS["mayura:v1"] / 100.0
SAARAS_INR_PER_MIN = STT_PAISE_PER_MIN / 100.0


def estimate_cost_inr(
    model: str,
    *,
    input_tokens: int | None = None,
    pages: int | None = None,
    chars: int | None = None,
    audio_secs: float | None = None,
    mode: str | None = None,
) -> float | None:
    m = model.lower()
    if "prism" in m and input_tokens:
        return round((input_tokens / 1_000_000) * PRISM_INR_PER_1M_INPUT, 5)
    if "clef" in m and input_tokens:
        return round((input_tokens / 1_000_000) * CLEF_INR_PER_1M_INPUT, 5)
    if "vision" in m and pages:
        if not mode:
            return None
        paise_per_page = EXTRACT_PAISE_PER_PAGE.get(mode.strip().lower())
        if paise_per_page is None:
            return None
        return round((pages * paise_per_page) / 100.0, 4)
    if "bulbul" in m and chars:
        rate = BULBUL_V4_FLASH_INR_PER_1K_CHARS if "v4" in m else BULBUL_V3_INR_PER_1K_CHARS
        return round((chars / 1000.0) * rate, 5)
    if ("mayura" in m or "translate" in m) and chars:
        return round((chars / 1000.0) * MAYURA_INR_PER_1K_CHARS, 5)
    if "saaras" in m and audio_secs:
        return round((audio_secs / 60.0) * SAARAS_INR_PER_MIN, 5)
    return None


def make_event(
    product: str,
    model: str,
    ms: int,
    *,
    source: str = "live",
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    pages: int | None = None,
    chars: int | None = None,
    audio_secs: float | None = None,
    mode: str | None = None,
    note: str | None = None,
) -> TelemetryEvent:
    cost = (
        0.0
        if source in {"fixture", "cache", "template"}
        else estimate_cost_inr(
            model,
            input_tokens=input_tokens,
            pages=pages,
            chars=chars,
            audio_secs=audio_secs,
            mode=mode,
        )
    )
    return TelemetryEvent(
        product=product,
        model=model,
        ms=ms,
        est_cost_inr=cost,
        source=source,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        pages=pages,
        note=note,
    )
