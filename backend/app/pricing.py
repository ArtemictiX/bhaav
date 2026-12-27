"""Mode-specific integer-paise pricing for Sarvam AI provider submissions.

All spend calculations use exact integer paise (100 paise = ₹1.00) with upward
rounding and fail-closed rejection for unknown or omitted operations, modes, or units.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from typing import Literal

OperationName = Literal[
    "extract",
    "digitize",
    "clef",
    "prism",
    "tts",
    "translate",
    "stt",
    "llm",
    "dictate",
    "embeddings",
    "voice_clone",
    "samvaad",
]


class UnknownPricingError(ValueError):
    """Raised when an operation, mode, or unit cannot be priced safely."""


# Verified Indus billing rates (integer paise per unit).
# Document AI Extract observed 27 Dec 2026: Basic = ₹1.00/page (100p), Advanced = ₹2.50/page (250p).
EXTRACT_PAISE_PER_PAGE: dict[str, int] = {
    "basic": 100,
    "advanced": 250,
}
DIGITIZE_PAISE_PER_PAGE = 50
TTS_PAISE_PER_1K_CHARS: dict[str, int] = {
    "bulbul:v4-flash": 200,
    "bulbul:v3": 300,
}
TRANSLATE_PAISE_PER_1K_CHARS: dict[str, int] = {
    "mayura:v1": 500,
    "sarvam-translate:v1": 500,
}
STT_MODELS: frozenset[str] = frozenset({"saaras:v4", "saaras:v3"})
STT_PAISE_PER_MIN = 49
STT_DIARIZATION_PAISE_PER_MIN = 59
CLEF_PAISE_PER_1M_INPUT = 2000
CLEF_MAX_INPUT_TOKENS = 65_536
PRISM_PAISE_PER_1M_INPUT = 400
PRISM_MAX_INPUT_TOKENS = 32_768

# Worst-case pre-call ceilings (integer paise) for fixed-context or bounded calls.
# Variable-token models (Clef/Prism) use their full documented context-window ceiling
# when exact token counts are omitted.
LLM_CEILING_PAISE: dict[str, int] = {
    "sarvam-105b": 50,
    "sarvam-105b-conversations": 50,
}
DICTATE_MODELS: frozenset[str] = frozenset({"dictate", "saaras:v4", "dictate-v1-2026-11-11"})
EMBEDDINGS_CEILING_PAISE: dict[str, int] = {
    "embeddinggemma-2": 10,
}
VOICE_CLONE_CEILING_PAISE: dict[str, int] = {
    "bulbul:v4-clone": 200,
    "content-studio-clone": 200,
}
SAMVAAD_CEILING_PAISE: dict[str, int] = {
    "samvaad-v1": 700,
}


def _require_pos_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise UnknownPricingError(f"{name} must be a positive integer")
    return value


def _require_non_neg_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise UnknownPricingError(f"{name} must be a non-negative integer")
    return value


def _require_pos_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise UnknownPricingError(f"{name} must be a positive finite number")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise UnknownPricingError(f"Invalid {name}") from exc
    if not dec.is_finite() or dec <= 0:
        raise UnknownPricingError(f"{name} must be a positive finite number")
    return dec


def _ceil_div(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def _norm_key(value: str | None) -> str:
    return (value or "").strip().lower()


def estimate_extract_paise(mode: str | None, pages: int = 1) -> int:
    """Return exact integer paise for Document AI Extract, failing closed on unknown modes."""
    norm = _norm_key(mode)
    if norm not in EXTRACT_PAISE_PER_PAGE:
        raise UnknownPricingError(f"Unknown Document AI extract mode: {mode!r}")
    count = _require_pos_int(pages, "pages")
    return EXTRACT_PAISE_PER_PAGE[norm] * count


def estimate_operation_paise(
    operation: str | None,
    *,
    mode: str | None = None,
    pages: int | None = None,
    chars: int | None = None,
    audio_secs: float | int | Decimal | None = None,
    input_tokens: int | None = None,
    diarization: bool = False,
) -> int:
    """Return worst-case integer paise for one provider submission. Fail closed if unknown or omitted."""
    op = _norm_key(operation)
    m = _norm_key(mode)

    if op == "extract":
        if pages is None:
            raise UnknownPricingError("Document AI extract requires an explicit verified page count")
        return estimate_extract_paise(m, pages=pages)

    if op == "digitize":
        if m not in {"digitize", "sarvam-vision"}:
            raise UnknownPricingError(f"Unknown digitize mode: {mode!r}")
        if pages is None:
            raise UnknownPricingError("Document AI digitize requires an explicit verified page count")
        count = _require_pos_int(pages, "pages")
        return DIGITIZE_PAISE_PER_PAGE * count

    if op == "clef":
        if m != "clef":
            raise UnknownPricingError(f"Unknown Clef model: {mode!r}")
        tokens = CLEF_MAX_INPUT_TOKENS if input_tokens is None else _require_pos_int(input_tokens, "input_tokens")
        return max(1, _ceil_div(tokens * CLEF_PAISE_PER_1M_INPUT, 1_000_000))

    if op == "prism":
        if m != "sarvam-prism":
            raise UnknownPricingError(f"Unknown Prism model: {mode!r}")
        tokens = PRISM_MAX_INPUT_TOKENS if input_tokens is None else _require_pos_int(input_tokens, "input_tokens")
        return max(1, _ceil_div(tokens * PRISM_PAISE_PER_1M_INPUT, 1_000_000))

    if op == "tts":
        if m not in TTS_PAISE_PER_1K_CHARS:
            raise UnknownPricingError(f"Unknown TTS model: {mode!r}")
        if chars is None:
            raise UnknownPricingError("TTS pricing requires an explicit positive char count")
        count = _require_pos_int(chars, "chars")
        return max(1, _ceil_div(count * TTS_PAISE_PER_1K_CHARS[m], 1000))

    if op == "translate":
        if m not in TRANSLATE_PAISE_PER_1K_CHARS:
            raise UnknownPricingError(f"Unknown translation model: {mode!r}")
        if chars is None:
            raise UnknownPricingError("Translation pricing requires an explicit positive char count")
        count = _require_pos_int(chars, "chars")
        return max(1, _ceil_div(count * TRANSLATE_PAISE_PER_1K_CHARS[m], 1000))

    if op == "stt":
        if m not in STT_MODELS:
            raise UnknownPricingError(f"Unknown STT model: {mode!r}")
        rate = STT_DIARIZATION_PAISE_PER_MIN if diarization else STT_PAISE_PER_MIN
        if audio_secs is not None:
            secs = _require_pos_decimal(audio_secs, "audio_secs")
            paise = int((secs * Decimal(rate) / Decimal(60)).to_integral_value(rounding=ROUND_CEILING))
            return max(1, paise)
        return rate  # REST cap is <= 30s; 1-minute ceiling strictly bounds a single REST upload.

    if op == "llm":
        if m not in LLM_CEILING_PAISE:
            raise UnknownPricingError(f"Unknown LLM model: {mode!r}")
        return LLM_CEILING_PAISE[m]

    if op == "dictate":
        if m not in DICTATE_MODELS:
            raise UnknownPricingError(f"Unknown Dictate model: {mode!r}")
        if audio_secs is not None:
            secs = _require_pos_decimal(audio_secs, "audio_secs")
            paise = int((secs * Decimal(STT_DIARIZATION_PAISE_PER_MIN) / Decimal(60)).to_integral_value(rounding=ROUND_CEILING))
            return max(1, paise)
        return STT_DIARIZATION_PAISE_PER_MIN

    if op == "embeddings":
        if m not in EMBEDDINGS_CEILING_PAISE:
            raise UnknownPricingError(f"Unknown embeddings model: {mode!r}")
        return EMBEDDINGS_CEILING_PAISE[m]

    if op == "voice_clone":
        if m not in VOICE_CLONE_CEILING_PAISE:
            raise UnknownPricingError(f"Unknown voice-clone model: {mode!r}")
        return VOICE_CLONE_CEILING_PAISE[m]

    if op == "samvaad":
        if m not in SAMVAAD_CEILING_PAISE:
            raise UnknownPricingError(f"Unknown Voice Agent model: {mode!r}")
        return SAMVAAD_CEILING_PAISE[m]

    raise UnknownPricingError(f"Unknown provider operation: {operation!r}")


@dataclass(frozen=True)
class BatchCharge:
    """One planned provider job plus its explicit retry budget."""

    operation: str
    mode: str | None = None
    pages: int | None = None
    chars: int | None = None
    audio_secs: float | int | Decimal | None = None
    input_tokens: int | None = None
    diarization: bool = False
    max_retries: int = 0

    def signature(self) -> tuple[str, str]:
        """Normalized (operation, mode) bucket used for per-operation runtime enforcement."""
        return (_norm_key(self.operation), _norm_key(self.mode))

    def attempt_paise(self) -> int:
        return estimate_operation_paise(
            self.operation,
            mode=self.mode,
            pages=self.pages,
            chars=self.chars,
            audio_secs=self.audio_secs,
            input_tokens=self.input_tokens,
            diarization=self.diarization,
        )

    def max_attempts(self) -> int:
        return 1 + _require_non_neg_int(self.max_retries, "max_retries")

    def worst_case_paise(self) -> int:
        return self.attempt_paise() * self.max_attempts()


def plan_batch_paise(charges: Sequence[BatchCharge]) -> tuple[int, int]:
    """Return (worst_case_paise, worst_case_attempts) for a planned batch, failing closed on any unknown item."""
    total_paise = 0
    total_attempts = 0
    for charge in charges:
        if not isinstance(charge, BatchCharge):
            raise UnknownPricingError("Each batch item must be a BatchCharge")
        total_paise += charge.worst_case_paise()
        total_attempts += charge.max_attempts()
    return total_paise, total_attempts


def format_paise_inr(paise: int) -> str:
    """Format an exact integer-paise value as ₹X.XX without binary float drift."""
    amount = _require_non_neg_int(paise, "paise")
    rupees, rem = divmod(amount, 100)
    return f"₹{rupees}.{rem:02d}"
