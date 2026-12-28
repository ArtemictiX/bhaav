"""Provider-free call rehearsal. Verification concerns the script only, never a payment."""
from decimal import Decimal
import re
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.math_engine import audit_math, audit_totals
from app.numbers import normalize_indic_digits, parse_inr
from app.schemas import Quote
from app.sectors import sector_checks


class CallRequest(BaseModel, extra="forbid"):
    quote: Quote
    lang: Literal["en-IN", "hi-IN"] = "en-IN"
    # Omitted for playback. An empty list starts a fresh interactive rehearsal.
    replies: list[Annotated[str, Field(min_length=1, max_length=96)]] | None = Field(default=None, max_length=2)


class CallScript(BaseModel):
    kind: Literal["subtotal", "row", "package"]
    turns: list[str]
    voice_lines: list[str]
    steps: tuple[str, str, str]
    suggestion: str | None
    recap: str | None


def _money(value: Decimal) -> str:
    whole, cents = f"{value:.2f}".split(".")
    groups = [whole[-3:]]
    whole = whole[:-3]
    while whole:
        groups.append(whole[-2:])
        whole = whole[:-2]
    return "₹" + ",".join(reversed(groups)) + (f".{cents}" if cents != "00" else "")


def _amount_matches(reply: str, expected: Decimal) -> bool:
    # An anchored, single amount only. Never mine numbers from conditional or negative prose.
    token = normalize_indic_digits(reply.strip())
    match = re.fullmatch(r"(?:₹|inr|rs\.?)?\s*(\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?:rupees?|रुपये|रुपए))?", token, re.I)
    return match is not None and parse_inr(match[1]) == expected


def _phrase(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!।")


def practice_call(req: CallRequest) -> CallScript:
    q = req.quote
    hi = req.lang == "hi-IN"
    findings, _ = audit_math(q)
    totals = audit_totals(q, findings, [])
    blocked = HTTPException(409, "Review the items first. This call needs one clear calculation or a package question.")
    if (not q.line_items or len({i.id for i in q.line_items}) != len(q.line_items)
            or any(not i.readable or i.amount is None for i in q.line_items)
            or totals["math_discrepancy_conflict"]):
        raise blocked

    intro = ("नमस्ते, मैं भाव की एआई असिस्टेंट हूँ। " if hi else
             "Hi, I’m BHAAV’s AI billing assistant. ")
    expected = None
    if not findings and q.vendor_type == "hospital" and "separate_charge" in sector_checks(q).values():
        kind = "package"
        question = ("एक बात समझनी थी। पैकेज में क्या शामिल है, और किन चीज़ों के पैसे अलग से लगेंगे?" if hi else
                    "Could you walk me through the package? What’s included, and what would we pay for separately?")
        offer = "मैं सूची भेज दूँगा।" if hi else "I’ll send the list."
        readback = ("शुक्रिया। जो चीज़ें पैकेज में नहीं हैं, उनके दाम भी लिखकर भेज देंगे?" if hi else
                    "Thanks. Could you include the exclusions and their charges in writing too?")
        recap = ("कृपया पैकेज की सूची और अलग शुल्क की शर्तें लिखकर भेजें।" if hi else
                 "Please send the package breakdown and the exclusions for separately billed items in writing.")
        steps = ("सूची का वादा", "दोबारा पूछा", "पुष्टि") if hi else ("List offered", "Read back", "Confirmed")
    elif len(findings) == 1 and findings[0].severity == "red":
        f = findings[0]
        expected, actual = f.expected, f.actual
        if (expected is None or actual is None or min(expected, actual) < 0
                or not f.delta or abs(f.delta) != totals["math_discrepancy_total"]):
            raise blocked
        if f.code == "SUBTOTAL_MISMATCH":
            kind = "subtotal"
            label = "सबटोटल" if hi else "subtotal"
            basis = "सब जोड़ने पर" if hi else "I get"
        elif f.code == "ROW_ARITHMETIC_MISMATCH" and len(f.row_ids) == 1:
            kind = "row"
            number = [i.id for i in q.line_items].index(f.row_ids[0]) + 1
            if q.line_items[number - 1].item_type in {"discount", "tax"}:
                raise blocked
            label = f"पंक्ति {number} की राशि" if hi else f"amount on line {number}"
            basis = "रेट के हिसाब से" if hi else "At that rate, I get"
        else:
            raise blocked
        offer = _money(expected)
        diff = _money(abs(expected - actual))
        if hi:
            direction = "ज़्यादा" if expected > actual else "कम"
            question = (f"बिल में {label} {_money(actual)} है। {basis} {offer} बनते हैं, यानी {diff} {direction}। "
                        "एक बार चेक कर लेंगे?")
            readback = f"तो {label} {offer} हुआ, सही समझी?"
            recap = f"कृपया जाँचें कि {label} {offer} है या नहीं और संशोधित बिल लिखकर भेजें।"
            steps = ("राशि बताई", "दोहराई", "पुष्टि")
        else:
            direction = "higher" if expected > actual else "lower"
            question = (f"Could you check the {label}? It says {_money(actual)}. "
                        f"{basis} {offer}. That’s {diff} {direction}.")
            readback = f"Thanks. So the correct {label} is {offer}, right?"
            recap = f"Could you verify the {label} of {offer} and send the corrected bill in writing?"
            steps = ("Amount stated", "Read back", "Confirmed")
    else:
        raise blocked

    confirm = "हाँ, पुष्टि करता हूँ।" if hi else "Yes, I confirm."
    replies = [offer, confirm] if req.replies is None else req.replies
    turns = [intro + question]
    if replies:
        valid = (_amount_matches(replies[0], expected) if expected is not None
                 else _phrase(replies[0]) == _phrase(offer))
        if not valid:
            raise HTTPException(409, "Use the suggested reply or the exact calculated amount alone.")
        turns.extend([offer, readback])
    if len(replies) == 2:
        if _phrase(replies[1]) not in {_phrase(confirm), "yes", "i confirm", "हाँ", "हां"}:
            raise HTTPException(409, "Confirmation unclear. Use the suggested reply only if you agree.")
        turns.append(confirm)
    # Spoken dialogue can be conversational. Interactive responses still use the
    # narrow amount/confirmation grammar above, never a user's raw words.
    voice_lines = turns.copy()
    if len(turns) >= 3:
        if kind == "package":
            voice_lines[1] = "जी, मैं आपको पूरी लिस्ट भेज देता हूँ।" if hi else "Sure, let me send you the full list."
        else:
            voice_lines[1] = f"जी, मैंने चेक किया। {offer} बनते हैं।" if hi else f"I’ve checked it. It comes to {offer}."
    if len(turns) == 4:
        voice_lines[3] = (("हाँ, दाम भी लिख दूँगा।" if hi else "Yes, I’ll include those charges too.")
                          if kind == "package" else ("जी, बिल्कुल सही है।" if hi else "Yes, that’s right."))
    return CallScript(kind=kind, turns=turns, voice_lines=voice_lines, steps=steps,
                      suggestion=None if len(turns) == 4 else confirm if replies else offer,
                      recap=recap if len(turns) == 4 else None)


def spoken_text(line: str, lang: str) -> str:
    """Read the audited string as rupees and paise without floating-point conversion."""
    def currency(m: re.Match[str]) -> str:
        whole = m[1].replace(",", "")
        cents = int(m[2] or "0")
        if lang == "hi-IN":
            return whole + (" रुपया" if whole == "1" else " रुपये") + (f" और {cents} पैसे" if cents else "")
        return whole + (" rupee" if whole == "1" else " rupees") + (f" and {cents} paise" if cents else "")
    return re.sub(r"₹(\d+(?:,\d+)*)(?:\.(\d{2}))?", currency, line.replace("BHAAV’s", "Bhaav’s"))


def practice_audio(line: str, lang: str, index: int) -> str:
    from app.sarvam.client import get_client, request_options
    from app.sarvam.rehearse import is_valid_tts_script

    text = spoken_text(line, lang)
    if not text or len(text) > 500 or not is_valid_tts_script(text, lang):
        raise HTTPException(422, "The practice line cannot be spoken safely.")
    response = get_client().text_to_speech.convert(
        request_options=request_options(operation="tts", mode="bulbul:v4-flash", chars=len(text)),
        model="bulbul:v4-flash", text=text, language_code=lang,
        speaker="ishita_enhi_companion" if index % 2 == 0 else "shubh_enhi_companion",
        output_audio_codec="mp3", enable_preprocessing=True, enable_cached_responses=True,
    )
    if not response.audios or not response.audios[0]:
        raise HTTPException(502, "No practice audio returned.")
    return response.audios[0]
