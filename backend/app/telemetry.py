from __future__ import annotations

from app.schemas import TelemetryEvent

# Verified rates from Indus dashboard & docs (INR)
PRISM_INR_PER_1M_INPUT = 4.0
CLEF_INR_PER_1M_INPUT = 20.0
VISION_EXTRACT_INR_PER_PAGE = 1.0
VISION_DIGITISE_INR_PER_PAGE = 0.5
BULBUL_V4_FLASH_INR_PER_1K_CHARS = 2.0
BULBUL_V3_INR_PER_1K_CHARS = 3.0
MAYURA_INR_PER_1K_CHARS = 5.0
SAARAS_INR_PER_MIN = 0.49


def estimate_cost_inr(
    model: str,
    *,
    input_tokens: int | None = None,
    pages: int | None = None,
    chars: int | None = None,
    audio_secs: float | None = None,
) -> float | None:
    m = model.lower()
    if "prism" in m and input_tokens:
        return round((input_tokens / 1_000_000) * PRISM_INR_PER_1M_INPUT, 5)
    if "clef" in m and input_tokens:
        return round((input_tokens / 1_000_000) * CLEF_INR_PER_1M_INPUT, 5)
    if "vision" in m and pages:
        return round(pages * VISION_EXTRACT_INR_PER_PAGE, 4)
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
