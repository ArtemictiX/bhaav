"""Provider-free call rehearsal. Verification concerns the script only, never a payment."""
from decimal import Decimal
import re
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.math_engine import audit_math, audit_totals
from app.numbers import normalize_indic_digits, parse_inr
from app.schemas import Quote
from app.sectors import PROMPTS, sector_checks


class CallRequest(BaseModel, extra="forbid"):
    quote: Quote
    lang: Literal["en-IN", "hi-IN"] = "en-IN"
    # Omitted for playback. An empty list starts a fresh interactive rehearsal.
    replies: list[Annotated[str, Field(min_length=1, max_length=96)]] | None = Field(default=None, max_length=2)


class CallScript(BaseModel):
    kind: Literal["subtotal", "row", "package"]
    turns: list[str]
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

    intro = ("नमस्ते। मैं भाव का एआई बिल सहायक हूँ। यह अभ्यास है। " if hi else
             "Hi, I’m BHAAV, an AI billing assistant. ")
    expected = None
    if not findings and q.vendor_type == "hospital" and "separate_charge" in sector_checks(q).values():
        kind = "package"
        question = PROMPTS["package_scope"].hi if hi else PROMPTS["package_scope"].en
        offer = "मैं सूची भेज दूँगा।" if hi else "I’ll send the list."
        readback = ("क्या आप पैकेज से बाहर के शुल्क लिखकर भेजेंगे?" if hi else
                    "Can you confirm you’ll send the exclusions in writing?")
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
            label = "उप-योग" if hi else "subtotal"
            basis = "मदों का जोड़" if hi else "The items add up to"
        elif f.code == "ROW_ARITHMETIC_MISMATCH" and len(f.row_ids) == 1:
            kind = "row"
            number = [i.id for i in q.line_items].index(f.row_ids[0]) + 1
            if q.line_items[number - 1].item_type in {"discount", "tax"}:
                raise blocked
            label = f"पंक्ति {number} की राशि" if hi else f"amount on line {number}"
            basis = "मात्रा और दर का गुणनफल" if hi else "Quantity times rate gives"
        else:
            raise blocked
        offer = _money(expected)
        diff = _money(abs(expected - actual))
        if hi:
            direction = "ज़्यादा" if expected > actual else "कम"
            question = (f"बिल में {label} {_money(actual)} है। {basis} {offer} है, यानी {diff} {direction}। "
                        "कृपया जाँचकर सही राशि बताइए।")
            readback = f"क्या आप पुष्टि करते हैं कि {label} {offer} है?"
            recap = f"कृपया जाँचें कि {label} {offer} है या नहीं और संशोधित बिल लिखकर भेजें।"
            steps = ("राशि बताई", "दोहराई", "पुष्टि")
        else:
            direction = "higher" if expected > actual else "lower"
            question = (f"The printed {label} is {_money(actual)}. {basis} {offer}, which is {diff} {direction}. "
                        "Can you verify the amount?")
            readback = f"Please confirm the revised {label} is {offer}."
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
    return CallScript(kind=kind, turns=turns, steps=steps,
                      suggestion=None if len(turns) == 4 else confirm if replies else offer,
                      recap=recap if len(turns) == 4 else None)
