from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")


def quantize_inr(val: Decimal) -> Decimal:
    """Round an INR Decimal cleanly to 2 decimal places using standard HALF_UP."""
    return val.quantize(CENT, rounding=ROUND_HALF_UP)

_CURRENCY_PREFIX_RE = re.compile(r"(?i)^(?:₹|rs\.?|inr)\s*")
_TRAILING_DASH_RE = re.compile(r"\s*/-\s*$")
_PERCENT_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*%?\s*$")
_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_GROUPED = re.compile(r"-?(?:\d{1,2}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
_INDIC_RUPEE_WORDS = (
    r"rupees?|रुपये|रुपए|रुपया|रुपयों|रुपीज|रु\.|টাকা|রুপি|ரூபாய|ரூ\.|రూపాయ|రూ\.|"
    r"રૂપિયા|રૂપિયો|રૂ\.|ರೂಪಾಯಿ|ರೂ\.|രൂപ|ਰੁਪਏ|ਰੁਪਿਆ|ਰੁਪਿਆਂ|ਰੁ\.|ଟଙ୍କା"
)
_CURRENCY_WORD = rf"(?:rs\.?|inr|{_INDIC_RUPEE_WORDS})(?![a-z])"
_FIGURE = r"\d+(?:,+\d+)*(?:\.\d+)?"
_RUPEE_MENTION_RE = re.compile(
    # A word ending in 'rs' (e.g. 'repairs') is not a currency prefix.
    rf"(?:(?P<before>[-−])\s*)?(?:₹|(?<!\w){_CURRENCY_WORD})\s*(?P<prefix>[-−]?{_FIGURE})"
    rf"|(?<![\d.,])(?P<suffix>[-−]?{_FIGURE})\s*(?:₹(?!\s*\d)|{_CURRENCY_WORD})",
    re.IGNORECASE,
)


def normalize_indic_digits(text: str) -> str:
    """Convert Unicode decimal digits (Devanagari, Bengali, Gujarati, Gurmukhi,
    Odia, Tamil, Telugu, Kannada, Malayalam, fullwidth) to ASCII 0-9."""
    if text.isascii():
        return text
    out: list[str] = []
    for ch in text:
        if "0" <= ch <= "9":
            out.append(ch)
        elif unicodedata.category(ch) == "Nd":
            out.append(str(unicodedata.digit(ch)))
        else:
            out.append(ch)
    return "".join(out)


def extract_currency_amounts(text: str, *, strict: bool = False) -> list[Decimal]:
    """Extract explicit rupee amounts mentioned in prose (including Indic digits)."""
    normalized = normalize_indic_digits(text)
    amounts: list[Decimal] = []
    for m in _RUPEE_MENTION_RE.finditer(normalized):
        token = (m["prefix"] or m["suffix"]).replace("−", "-")
        if m["before"]:
            token = "-" + token.lstrip("-")
        if strict and "," in token and not _GROUPED.fullmatch(token):
            raise ValueError("Invalid currency grouping")
        # Compare exact values. Rounding here can hide an altered amount.
        amounts.append(Decimal(token.replace(",", "")))
    return amounts


def parse_inr(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parse Indian currency strings like '₹1,45,000/-', 'Rs. 8,500.50', '₹२,४००', 'INR 2400'.

    Returns None for blanks, placeholders, or unparseable garbage.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            d = Decimal(str(value))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None

    text = normalize_indic_digits(str(value).strip())
    if not text or text in {"-", "—", "–", "N/A", "n/a", "NA", "na", "nil", "NIL"}:
        return None

    # Strip leading currency tokens and trailing '/-'
    text = _CURRENCY_PREFIX_RE.sub("", text).strip()
    text = _TRAILING_DASH_RE.sub("", text).strip()
    # Handle trailing currency markers like "8500 Rs" or "8500 INR"
    text = re.sub(r"(?i)\s*(?:₹|rs\.?|inr)$", "", text).strip()
    if "," in text:
        if not _GROUPED.fullmatch(text):
            return None
        text = text.replace(",", "")

    # Reject anything that isn't a plain signed decimal number
    if not _NUMBER_RE.match(text):
        return None

    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def parse_percent(value: str | int | float | Decimal | None) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, (int, float)):
        try:
            d = Decimal(str(value))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    m = _PERCENT_RE.match(normalize_indic_digits(str(value)))
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:
        return None


def parse_quantity(value: str | int | float | Decimal | None) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, (int, float)):
        try:
            d = Decimal(str(value))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    text = normalize_indic_digits(str(value).strip())
    if "," in text:
        number = re.fullmatch(r"(-?[\d,]+(?:\.\d+)?)\s*[^\d,]*", text)
        if not number or not _GROUPED.fullmatch(number[1]):
            return None
        text = number[1].replace(",", "")
    if not text:
        return None
    m = re.match(r"^(-?\d+(?:\.\d+)?)", text)
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:
        return None
