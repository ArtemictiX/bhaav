from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from typing import Any, Literal

import httpx
from fastapi import HTTPException

from app.config import get_settings
from app.sectors import PROMPTS, SECTORS
from app.math_engine import build_verdict_text
from app.numbers import normalize_indic_digits, parse_inr
from app.sarvam.client import get_client, request_options
from app.sarvam.decisions import decide
from app.sarvam.translate import SupportedLangCode, translate_text
from app.schemas import (
    MathFinding,
    MathStatus,
    Quote,
    RehearseMeters,
    RehearseStartRequest,
    RehearseTurnRequest,
    RehearseTurnResponse,
    RuleFinding,
    TelemetryEvent,
    TranscribeResponse,
    VerdictSpeakResponse,
)
from app.telemetry import make_event

LangCode = Literal["hi-IN", "en-IN"]

# <= 50 keyterms for saaras:v4 Indian quote/rehearsal vocabulary
BHAAV_KEYTERMS: list[str] = [
    "consumables",
    "misc consumables",
    "clutch overhaul",
    "clutch fitting",
    "OEM",
    "aftermarket",
    "GST",
    "GSTIN",
    "labour",
    "mazdoori",
    "itemized",
    "breakup",
    "warranty",
    "old parts",
    "security deposit",
    "painting deduction",
    "wear and tear",
    "putty",
    "Tractor Emulsion",
    "Royale",
    "kaccha estimate",
    "subtotal",
    "engine flush",
    "tax invoice",
    "rupees",
]

# Verified v4-flash speakers from installed sarvamai SDK across all 10 Indian languages + English
V4_SPEAKERS: dict[str, dict[str, str]] = {
    "hi-IN": {
        "garage": "amit_hi_conversational",
        "contractor": "rahul_hi_conversational",
        "landlord": "ratan_hi_customer_expressive",
        "default": "amit_hi_conversational",
    },
    "en-IN": {
        "garage": "simran_en_automobile",
        "contractor": "ishita_enhi_companion",
        "landlord": "rohan_en_recovery",
        "default": "ishita_enhi_companion",
    },
    "bn-IN": {"default": "roopa_bn_conversational"},
    "ta-IN": {"default": "gokul_ta_narration"},
    "te-IN": {"default": "kavitha_te_conversation"},
    "mr-IN": {"default": "ishita_mr_conversational"},
    "gu-IN": {"default": "pooja_gu_conversational"},
    "kn-IN": {"default": "chaitra_kn_conversation"},
    "ml-IN": {"default": "anagha_ml_companion"},
    "pa-IN": {"default": "anand_pa_conversation"},
    "od-IN": {"default": "ashis_or_customer"},
}

V3_FALLBACK_SPEAKERS: dict[str, str] = {
    "hi-IN": "aditya",
    "en-IN": "aditya",
    "bn-IN": "roopa",
    "ta-IN": "gokul",
    "te-IN": "kavitha",
    "mr-IN": "ishita",
    "gu-IN": "pooja",
    "kn-IN": "kavya",
    "ml-IN": "priya",
    "pa-IN": "anand",
    "od-IN": "aditya",
}

_SCRIPT_REGEXES: dict[str, re.Pattern[str]] = {
    "hi-IN": re.compile(r"[\u0900-\u097F]"),
    "mr-IN": re.compile(r"[\u0900-\u097F]"),
    "bn-IN": re.compile(r"[\u0980-\u09FF]"),
    "pa-IN": re.compile(r"[\u0A00-\u0A7F]"),
    "gu-IN": re.compile(r"[\u0A80-\u0AFF]"),
    "od-IN": re.compile(r"[\u0B00-\u0B7F]"),
    "ta-IN": re.compile(r"[\u0B80-\u0BFF]"),
    "te-IN": re.compile(r"[\u0C00-\u0C7F]"),
    "kn-IN": re.compile(r"[\u0C80-\u0CFF]"),
    "ml-IN": re.compile(r"[\u0D00-\u0D7F]"),
}
_LATIN_RE = re.compile(r"[A-Za-z]")


def is_valid_tts_script(text: str, lang: SupportedLangCode) -> bool:
    """Guard bulbul:v4-flash against fully romanized Indic text (which degrades TTS quality)."""
    if lang == "en-IN":
        return True
    script_re = _SCRIPT_REGEXES.get(lang)
    if script_re is None:
        return True
    # Native numerals alone do not establish the language of a sentence.
    indic_chars = sum(ch.isalpha() for ch in script_re.findall(text))
    lat_chars = len(_LATIN_RE.findall(text))
    total = indic_chars + lat_chars
    if total == 0:
        return False
    # Require at least 35% native script for Indic languages (allows GST/OEM loanwords)
    return (indic_chars / total) >= 0.35


def _vendor_label(vendor_type: str) -> str:
    return {
        "garage": "local car garage service advisor",
        "contractor": "home painting / interior contractor",
        "landlord": "apartment landlord / property manager",
        "caterer": "event caterer",
        "lab": "diagnostic lab billing desk",
        "hospital": "hospital billing clerk",
        "import": "import freight agent",
        "export": "export freight agent",
    }.get(vendor_type, "service vendor")


def _opening_line(req: RehearseStartRequest) -> tuple[str, list[str]]:
    amt = f"₹{req.row_amount}" if req.row_amount else ""
    if req.vendor_type in SECTORS:
        question = PROMPTS.get(req.flag_label, PROMPTS["itemisation"])
        if req.lang == "hi-IN":
            return (f"बिल में {req.row_description} के लिए {amt} लिखा है। आपको कौन सा विवरण चाहिए?",
                    [question.hi, "कृपया इस शुल्क का आधार लिखकर भेजें।"])
        return (f"I see {req.row_description} {amt} on the {SECTORS[req.vendor_type][0]}. What would you like me to check?",
                [question.en, "Could you send the supporting document for this charge?"])
    if req.lang == "hi-IN":
        if req.vendor_type == "landlord":
            line = (
                f"अरे भाई, {req.row_description} {amt} तो हर टेनेंट के लिए स्टैंडर्ड कटौती है — "
                "पूरा फ्लैट पेंट करवाना पड़ता है, इसमें कम नहीं हो सकता।"
            )
            tips = [
                "सर, एग्रीमेंट में ब्लैंकेट कटौती नहीं है — कृपया पेंटर का असली आइटमाइज्ड बिल शेयर कर दीजिए।",
                "हमने घर नॉर्मल हालत में हैंडओवर किया है; एक्चुअल रिपेयर की रसीद पर हम तुरंत सेटल कर देंगे।",
            ]
        elif req.vendor_type == "contractor":
            line = (
                f"सर, {req.row_description} {amt} पूरा पैकेज रेट है — "
                "इसमें पेंट और लेबर सब मिलाकर ही बताया है, अलग से क्या लिखना!"
            )
            tips = [
                "भैया, एडवांस देने से पहले कृपया sq.ft एरिया, कोट्स की संख्या और पेंट ब्रांड लिखकर दे दीजिए।",
                "रेट फाइनल करने के लिए बस ब्रांड और मटेरियल का छोटा ब्रेकअप व्हाट्सएप कर दीजिए।",
            ]
        else:
            line = (
                f"अरे सर, {req.row_description} {amt} तो वर्कशॉप का स्टैंडर्ड चार्ज है — "
                "ऑरिजिनल काम किया है, इसमें कम नहीं हो पाएगा!"
            )
            tips = [
                f"सर, काम अच्छे से करवाना है — बस {req.row_description} में क्या-क्या शामिल है उसका छोटा ब्रेकअप दिखा दीजिए।",
                "कृपया बताइए यह जनरल लेबर से अलग कैसे है, और पुराना बदला हुआ पार्ट वापस मिलेगा न?",
            ]
        return line, tips

    if req.vendor_type == "landlord":
        line = (
            f"Look, {req.row_description} {amt} is standard for every tenant moving out — "
            "we always deduct this for repainting and cleaning."
        )
        tips = [
            "Could you please share the itemized painter/contractor invoice? Normal wear and tear isn't deductible without actual bills.",
            "I'm happy to settle actual documented repairs — please send the receipt and exit-clause reference.",
        ]
    elif req.vendor_type == "contractor":
        line = (
            f"Sir, {req.row_description} {amt} is a full package rate — "
            "material and labour are all bundled together, no need to break it down."
        )
        tips = [
            "Before I pay the advance, could you note the sq.ft area, number of coats, and exact paint brand in writing?",
            "I'd love to confirm today — just share a quick material vs labour breakup with brand names.",
        ]
    else:
        line = (
            f"Sir, {req.row_description} {amt} is our standard workshop charge — "
            "we use good quality material, we can't reduce it."
        )
        tips = [
            f"I appreciate the work — could you please share an itemized breakup of what's inside {req.row_description}?",
            "Could you clarify the OEM vs aftermarket part brand and confirm old parts will be returned?",
        ]
    return line, tips


def _synthesize_tts(
    text: str,
    lang: SupportedLangCode,
    vendor_type: str,
    events: list[TelemetryEvent] | None,
) -> tuple[str | None, str | None]:
    settings = get_settings()
    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        return None, None

    if len(text) > 500:
        if events is not None:
            events.append(make_event("Bulbul", "bulbul:v4-flash", 0, source="abstain", note="Full script exceeds the speech limit"))
        return None, None

    if not is_valid_tts_script(text, lang):
        # Safety net: never send degraded romanized Hindi to bulbul:v4-flash
        if events is not None:
            events.append(
                make_event("Bulbul", "bulbul:v4-flash", 0, source="abstain", note=f"script validator skipped non-native {lang}")
            )
        return None, None

    speaker = V4_SPEAKERS.get(lang, V4_SPEAKERS["en-IN"]).get(
        vendor_type, V4_SPEAKERS.get(lang, V4_SPEAKERS["en-IN"])["default"]
    )
    client = get_client()
    t0 = time.perf_counter()
    try:
        resp = client.text_to_speech.convert(
            request_options=request_options(operation="tts", mode="bulbul:v4-flash", chars=max(1, len(text))),
            text=text,
            language_code=lang,
            speaker=speaker,  # type: ignore[arg-type]
            model="bulbul:v4-flash",
            enable_preprocessing=True,
            output_audio_codec="mp3",
            enable_cached_responses=True,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        audio = resp.audios[0] if resp.audios else None
        if not audio:
            raise ValueError("Missing audio")
        if events is not None:
            events.append(
                make_event(
                    "Bulbul",
                    "bulbul:v4-flash",
                    ms,
                    source="live",
                    chars=len(text),
                    note=f"speaker={speaker}, chars={len(text)}",
                )
            )
        return audio, "audio/mpeg" if audio else None
    except HTTPException:
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "Bulbul",
                    "bulbul:v4-flash",
                    ms,
                    source="abstain",
                    note="daily provider budget reached; skipped v3 fallback",
                )
            )
        return None, None
    except Exception:
        # Automatic fallback to bulbul:v3
        t1 = time.perf_counter()
        try:
            v3_speaker = V3_FALLBACK_SPEAKERS.get(lang, "aditya")
            resp = client.text_to_speech.convert(
                request_options=request_options(operation="tts", mode="bulbul:v3", chars=max(1, len(text))),
                text=text,
                language_code=lang,
                speaker=v3_speaker,  # type: ignore[arg-type]
                model="bulbul:v3",
                enable_preprocessing=True,
                output_audio_codec="mp3",
            )
            ms = int((time.perf_counter() - t1) * 1000)
            audio = resp.audios[0] if resp.audios else None
            if not audio:
                raise ValueError("Missing fallback audio")
            if events is not None:
                events.append(
                    make_event(
                        "Bulbul",
                        "bulbul:v3",
                        ms,
                        source="fallback",
                        chars=len(text),
                        note=f"v3 fallback speaker={v3_speaker}",
                    )
                )
            return audio, "audio/mpeg" if audio else None
        except HTTPException:
            ms = int((time.perf_counter() - t1) * 1000)
            if events is not None:
                events.append(
                    make_event("Bulbul", "bulbul:v3", ms, source="abstain", note="daily provider budget reached")
                )
            return None, None
        except Exception as exc:
            ms = int((time.perf_counter() - t1) * 1000)
            if events is not None:
                events.append(
                    make_event("Bulbul", "bulbul:v4-flash", ms, source="abstain", note=f"TTS failed: {type(exc).__name__}")
                )
            return None, None


def _score_turn_fixture(user_text: str) -> RehearseMeters:
    """Deterministic fixture-mode meter scorer so Stage 2 is immediately testable without an API key."""
    t = user_text.lower()
    rude_words = ("cheat", "scam", "fraud", "chor", "loot", "stupid", "nonsense", "police", "bakwas", "dhokha")
    polite_words = ("please", "sir", "ji", "kripya", "कृपया", "सर", "भैया", "thanks", "appreciate", "request", "kindly", "share", "bata")
    spec_words = ("breakup", "breakdown", "itemized", "bill", "invoice", "receipt", "oem", "brand", "sq", "coat", "old part", "warranty", "gstin", "ब्रेकअप", "बिल", "रसीद", "ब्रांड", "पार्ट", "वारंटी", "लिखकर", "अलग")
    cave_words = ("ok fine", "chalo theek hai", "leave it", "i will pay", "de deta", "never mind")

    is_rude = any(w in t for w in rude_words)
    is_polite = any(w in t for w in polite_words) and not is_rude
    asked_spec = any(w in t for w in spec_words)
    caved = any(w in t for w in cave_words)

    politeness = 0.22 if is_rude else (0.91 if is_polite else 0.72)
    spec = 0.89 if asked_spec else 0.34
    anchor = 0.25 if caved else (0.88 if (asked_spec or len(t) > 25) else 0.55)

    if is_rude:
        outcome = "defensive"
    elif anchor >= 0.70 and politeness >= 0.65 and spec >= 0.70:
        outcome = "conceding"
    else:
        outcome = "firm_pushback"

    return RehearseMeters(
        anchor_held=anchor,
        politeness_kept=politeness,
        spec_requested=spec,
        outcome=outcome,  # type: ignore[arg-type]
        source="fixture",
    )


def _score_turn_live(req: RehearseTurnRequest, events: list[TelemetryEvent] | None) -> RehearseMeters:
    settings = get_settings()
    state = json.dumps(
        {
            "vendor_type": req.vendor_type,
            "disputed_row": req.row_description,
            "amount": req.row_amount,
            "flag": req.flag_label,
            "history": [m.model_dump() for m in req.history[-4:]],
            "latest_user_reply": req.user_text,
        },
        ensure_ascii=False,
    )
    questions = {
        "anchor_held": {
            "type": "noul",
            "instructions": "Did the user stay firm on their question about the disputed charge without caving in?",
        },
        "politeness_kept": {
            "type": "noul",
            "instructions": "Did the user remain polite, calm, and respectful (non-accusatory)?",
        },
        "spec_requested": {
            "type": "noul",
            "instructions": "Did the user ask for a concrete itemized breakdown, receipt, brand/grade, or math correction?",
        },
        "escalation_risk": {
            "type": "noul",
            "instructions": "Does latest_user_reply use threats, accusations or hostility that risk escalating the discussion?",
        },
    }
    if req.row_amount and re.search(r"\d", req.user_text):
        questions["amount_grounding"] = {
            "type": "noul",
            "instructions": "Does latest_user_reply accurately cite the disputed amount, without inventing a price or claiming savings?",
        }
    if any(m.role == "vendor" for m in req.history[-4:]):
        questions["prior_vendor_commitment"] = {
            "type": "noul",
            "instructions": "Did the most recent vendor message in history explicitly agree to provide written evidence or a revised bill? Vague reassurance does not count.",
        }
    res = decide(settings.prism_model, state, questions, events=events)

    def advisory(key: str) -> float | None:
        entry = res.get(key) or {}
        if key not in questions or entry.get("source") != "sarvam-prism" or entry.get("type") != "noul":
            return None
        return entry.get("confidence")

    def _p(key: str) -> float:
        entry = res.get(key) or {}
        val = entry.get("confidence")
        return float(val) if val is not None else 0.5

    anchor = _p("anchor_held")
    polite = _p("politeness_kept")
    spec = _p("spec_requested")
    src = (res.get("anchor_held") or {}).get("source", "abstain")
    if any((res.get(key) or {}).get("confidence") is None for key in ("anchor_held", "politeness_kept", "spec_requested")):
        src = "abstain"

    if src == "abstain":
        outcome = "neutral"
    elif polite < 0.45:
        outcome = "defensive"
    elif anchor >= 0.70 and polite >= 0.65 and spec >= 0.70:
        outcome = "conceding"
    else:
        outcome = "firm_pushback"

    return RehearseMeters(
        anchor_held=round(anchor, 2),
        politeness_kept=round(polite, 2),
        spec_requested=round(spec, 2),
        amount_grounding=advisory("amount_grounding"),
        escalation_risk=advisory("escalation_risk"),
        prior_vendor_commitment=advisory("prior_vendor_commitment"),
        outcome=outcome,  # type: ignore[arg-type]
        source=src,
    )


def _fixture_vendor_reply(req: RehearseTurnRequest, meters: RehearseMeters) -> tuple[str, str, list[str]]:
    if req.vendor_type in SECTORS:
        hi = req.lang == "hi-IN"
        question = PROMPTS.get(req.flag_label, PROMPTS["itemisation"])
        if meters.outcome == "conceding":
            return ("मैं इस मद का लिखित हिसाब भेज दूँगा।" if hi else "I'll send the calculation for this line.",
                    "Check the written figures against the bill.",
                    ["धन्यवाद। कृपया कुल रकम भी लिखें।" if hi else "Thank you. Please include the total due."])
        return ("किस मद का हिसाब चाहिए?" if hi else "Which part of the charge should I break down?",
                "Ask for the calculation and a supporting record.", [question.hi if hi else question.en])
    if req.lang == "hi-IN":
        if meters.outcome == "conceding":
            reply = (
                f"ठीक है सर, आप सही कह रहे हैं — मैं अभी {req.row_description} का पूरा आइटमाइज्ड ब्रेकअप "
                "और जो आइटम ज़रूरी नहीं है उसे हटाकर नया एस्टीमेट व्हाट्सएप कर देता हूँ।"
            )
            tip = "Great turn! Polite + concrete breakdown request unlocked itemization without friction."
            chips = [
                "धन्यवाद सर, नया एस्टीमेट और वारंटी डिटेल मिलते ही मैं कन्फर्म कर दूँगा।",
            ]
        elif meters.outcome == "defensive":
            reply = (
                "देखिए सर, ऐसे इल्ज़ाम मत लगाइए — हम सालों से ईमानदारी से काम कर रहे हैं। "
                "आपको नहीं करवाना तो कहीं और से कोटेशन ले लीजिए।"
            )
            tip = "Politeness dropped — accusatory words trigger defensiveness. Reset calmly and ask for the written breakup."
            chips = [
                "माफ़ कीजिए सर, मेरा मतलब गलत नहीं था — बस पारदर्शिता के लिए छोटा ब्रेकअप देख लूँ तो तुरंत आगे बढ़ें।",
            ]
        else:
            reply = (
                f"सर, {req.row_description} में छोटे-मोटे पार्ट्स और खर्च जुड़ जाते हैं, "
                "आप बताइए आपको इसमें कौन-सी बात क्लियर चाहिए?"
            )
            tip = "Good tone, now ask specifically for an itemized breakup, brand/OEM grade, or invoice."
            chips = [
                f"कृपया {req.row_description} के हर आइटम का नाम और रेट अलग-अलग लिखकर भेज दीजिए।",
                "कौन सा ब्रांड इस्तेमाल होगा और पुराना पार्ट वापस मिलेगा न?",
            ]
        return reply, tip, chips

    if meters.outcome == "conceding":
        reply = (
            f"Fair enough sir — let me write down the itemized breakup for {req.row_description} "
            "and remove anything optional, then send you the revised quote on WhatsApp."
        )
        tip = "Strong turn! Holding your anchor politely while asking for a concrete spec unlocked transparency."
        chips = ["Thank you — once the itemized quote and warranty note arrive, I'll confirm right away."]
    elif meters.outcome == "defensive":
        reply = (
            "Please don't accuse us like that — we've been doing honest work for years. "
            "If you don't trust our estimate, you're free to check elsewhere."
        )
        tip = "Accusatory phrasing made the vendor defensive. De-escalate and ask calmly for itemization."
        chips = ["Apologies, I didn't mean any offense — I just need a simple itemized breakup before approving."]
    else:
        reply = (
            f"Sir, {req.row_description} covers several small items and overheads — "
            "what exactly would you like clarified?"
        )
        tip = "Stay polite and ask explicitly for the itemized breakdown, exact brand/grade, or receipt."
        chips = [
            f"Could you list each item and rate inside {req.row_description} separately?",
            "Please confirm the exact brand/OEM grade and share it in writing.",
        ]
    return reply, tip, chips


def start_rehearsal(req: RehearseStartRequest) -> RehearseTurnResponse:
    events: list[TelemetryEvent] = []
    opening, suggested = _opening_line(req)
    audio_b64, audio_mime = (
        _synthesize_tts(opening, req.lang, req.vendor_type, events)
        if req.generate_audio
        else (None, None)
    )
    return RehearseTurnResponse(
        vendor_reply=opening,
        audio_base64=audio_b64,
        audio_mime=audio_mime,
        meters=None,
        coach_tip="Ask for the calculation in writing. Keep personal details out of your reply.",
        suggested_replies=suggested,
        telemetry=events,
    )


def _grounded_reply(text: str, row_amount: str | None) -> bool:
    """Only an exact INR citation of this row can introduce figures into speech."""
    text = normalize_indic_digits(text)
    amount = parse_inr(row_amount)
    if re.search(r"[+−-]\s*(?:₹|INR|Rs\.?)", text, re.I):
        return False
    if amount is not None and amount >= 0:
        def check(match: re.Match[str]) -> str:
            return "" if parse_inr(match[1]) == amount else match[0]

        text = re.sub(r"(?<!\w)(?:₹|INR|Rs\.?)\s*(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)(?!\w|[.,]\d)", check, text, flags=re.I)
    return not re.search(
        r"[\d₹$£€¥%]|\b(?:rs|inr|usd|rupees?|dollars?|hundred|thousand|lakh|crore)s?\b|रुप[यए]|हज़ार|हजार|लाख|करोड़|सौ",
        text, re.I,
    )


def step_rehearsal(req: RehearseTurnRequest) -> RehearseTurnResponse:
    settings = get_settings()
    events: list[TelemetryEvent] = []

    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        meters = _score_turn_fixture(req.user_text)
        events.append(make_event("Sarvam Prism", settings.prism_model, 0, source="fixture", note="rehearsal turn meters"))
        reply, tip, chips = _fixture_vendor_reply(req, meters)
        events.append(make_event("Sarvam 105B", "sarvam-105b-conversations", 0, source="fixture", note="vendor persona"))
        return RehearseTurnResponse(
            vendor_reply=reply,
            audio_base64=None,
            audio_mime=None,
            meters=meters,
            coach_tip=tip,
            suggested_replies=chips,
            telemetry=events,
        )

    # Live Stage 2 loop: Prism steers 105B-Conversations -> script validator -> Bulbul v4 Flash
    meters = _score_turn_live(req, events)
    behavior_directive = {
        "conceding": "The customer was polite AND asked for a concrete spec/breakdown. Soften your stance, agree to share an itemized breakdown or remove optional items, and stay realistic.",
        "defensive": "The customer sounded accusatory or rude. Become mildly defensive and guarded, pushing back without being abusive.",
        "firm_pushback": "The customer was polite but vague. Stay politely firm and ask what exact detail they want clarified.",
        "neutral": "Respond realistically as a mildly busy Indian vendor.",
    }[meters.outcome]

    lang_rule = (
        "Reply ONLY in natural conversational Devanagari Hindi (you may keep short English words like GST, OEM, WhatsApp). Do NOT write romanized Hindi."
        if req.lang == "hi-IN"
        else "Reply in natural Indian English."
    )

    system_msg = (
        f"You are roleplaying a realistic Indian {_vendor_label(req.vendor_type)} discussing row "
        f"'{req.row_description}' (₹{req.row_amount or 'unspecified'}, issue: {req.flag_label}).\n"
        f"BEHAVIOR FOR THIS TURN: {behavior_directive}\n"
        f"{lang_rule}\n"
        "Keep reply under 2 short sentences (<= 220 characters). Never invent fake market statistics. "
        "Avoid numbers. If necessary cite only the original charge using ₹ and digits. Never invent a discount. "
        "Discuss billing only. No medical, insurance coverage, customs or legal advice. Never request personal details."
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": system_msg}]
    for m in req.history[-4:]:
        messages.append({"role": "assistant" if m.role == "vendor" else "user", "content": m.text})
    messages.append({"role": "user", "content": req.user_text})

    t0 = time.perf_counter()
    reply_text = ""
    try:
        client = get_client()
        kwargs: dict[str, Any] = dict(
            model="sarvam-105b-conversations",
            messages=messages,
            temperature=0.4,
            max_tokens=160,
        )
        # Only fall back on TypeError (SDK kwarg mismatch); never double-bill on transient API errors.
        try:
            resp = client.chat.completions_v2(
                **kwargs,
                reasoning_effort="none",
                request_options=request_options(operation="llm", mode="sarvam-105b-conversations"),
            )  # type: ignore[arg-type]
        except TypeError as exc:
            if "unexpected keyword argument 'reasoning_effort'" not in str(exc):
                raise
            resp = client.chat.completions_v2(
                **kwargs,
                request_options=request_options(operation="llm", mode="sarvam-105b-conversations", is_retry=True),
            )  # type: ignore[arg-type]
        ms = int((time.perf_counter() - t0) * 1000)
        reply_text = (resp.choices[0].message.content or "").strip()  # type: ignore[union-attr]
        events.append(make_event("Sarvam 105B", "sarvam-105b-conversations", ms, source="live"))
    except HTTPException:
        ms = int((time.perf_counter() - t0) * 1000)
        events.append(
            make_event(
                "Sarvam 105B",
                "sarvam-105b-conversations",
                ms,
                source="template",
                note="daily provider budget reached; used deterministic reply",
            )
        )
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        events.append(
            make_event("Sarvam 105B", "sarvam-105b-conversations", ms, source="template", note=f"fallback: {type(exc).__name__}")
        )

    fallback_reply, tip, chips = _fixture_vendor_reply(req, meters)
    ungrounded_price = not _grounded_reply(reply_text, req.row_amount)
    too_long = len(reply_text) > 400
    if not reply_text or too_long or not is_valid_tts_script(reply_text, req.lang) or ungrounded_price:
        if ungrounded_price or too_long:
            events.append(
                make_event(
                    "Sarvam 105B",
                    "sarvam-105b-conversations",
                    0,
                    source="template",
                    note=(
                        "rejected overlong reply (>400 chars); used deterministic reply"
                        if too_long and not ungrounded_price
                        else "rejected ungrounded rupee figure; used deterministic reply"
                    ),
                )
            )
        reply_text = fallback_reply

    audio_b64, audio_mime = (
        _synthesize_tts(reply_text, req.lang, req.vendor_type, events)
        if req.generate_audio
        else (None, None)
    )
    return RehearseTurnResponse(
        vendor_reply=reply_text,
        audio_base64=audio_b64,
        audio_mime=audio_mime,
        meters=meters,
        coach_tip=tip,
        suggested_replies=chips,
        telemetry=events,
    )


def transcribe_rehearsal_audio(
    audio_bytes: bytes,
    filename: str,
    mime_type: str,
) -> TranscribeResponse:
    settings = get_settings()
    events: list[TelemetryEvent] = []
    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        events.append(make_event("Saaras", "saaras:v4", 0, source="fixture", note="key not configured"))
        return TranscribeResponse(
            transcript="",
            language_code=None,
            source="fixture",
            telemetry=events,
        )

    codec_map = {
        "audio/webm": "webm",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/mpeg": "mp3",
        "audio/mp3": "mp3",
        "audio/ogg": "ogg",
        "audio/mp4": "mp4",
    }
    codec = codec_map.get(mime_type.lower().split(";")[0].strip())

    client = get_client()
    t0 = time.perf_counter()
    kwargs: dict[str, Any] = dict(
        file=(filename, audio_bytes, mime_type),
        model="saaras:v4",
        mode="codemix",
        language_code="unknown",
        keyterms=BHAAV_KEYTERMS,
    )
    if codec:
        kwargs["input_audio_codec"] = codec
    options = request_options(operation="stt", mode="saaras:v4")
    try:
        resp = client.speech_to_text.transcribe(**kwargs, request_options=options)  # type: ignore[arg-type]
    except (TimeoutError, httpx.TimeoutException):
        raise HTTPException(504, "Transcription timed out. Type your reply to continue.") from None
    except HTTPException:
        raise
    except Exception:
        # Keep provider error bodies and audio metadata out of HTTP responses and logs.
        raise HTTPException(503, "Transcription is unavailable. Type your reply to continue.") from None
    ms = int((time.perf_counter() - t0) * 1000)
    events.append(
        make_event(
            "Saaras",
            "saaras:v4",
            ms,
            source="live",
            note=f"lang={resp.language_code or 'auto'}",
        )
    )
    return TranscribeResponse(
        transcript=resp.transcript,
        language_code=resp.language_code,
        source="live",
        telemetry=events,
    )


def build_verdict_script(
    quote: Quote,
    math_findings: list[MathFinding],
    math_status: MathStatus,
    rule_findings: list[RuleFinding],
    *,
    lang: LangCode = "hi-IN",
) -> str:
    """Delegate to the single deterministic server verdict shared across UI and TTS."""
    return build_verdict_text(quote, math_findings, math_status, rule_findings, lang=lang)


def _recorded_garage_verdict(
    quote: Quote,
    lang: SupportedLangCode,
    math_findings: list[MathFinding],
    math_status: MathStatus,
    rule_findings: list[RuleFinding],
) -> VerdictSpeakResponse | None:
    """Serve pre-recorded live Bulbul v4 Flash sample audio ONLY for the unmodified synthetic garage quote.

    Verifies exact quote match plus SHA-256 pins on extract.json and canonical EN/HI verdicts so future
    edits to sample inputs or verdict templates can never silently replay stale audio.
    """
    settings = get_settings()
    garage_dir = settings.samples_dir / "synthetic_garage"
    extract_path = garage_dir / "extract.json"
    manifest_path = garage_dir / "verdicts" / "manifest.json"
    if not extract_path.is_file() or not manifest_path.is_file():
        return None
    try:
        extract_bytes = extract_path.read_bytes()
        canonical = Quote.model_validate_json(extract_bytes)
        if quote.model_dump() != canonical.model_dump():
            return None
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        meta = manifest.get("_meta")
        if not isinstance(meta, dict):
            return None
        # The recording manifest may be built on Windows and served from a Linux checkout.
        # Permit only newline conversion. Keep all other bytes and both script pins exact.
        lf = extract_bytes.replace(b"\r\n", b"\n")
        if meta.get("canonical_quote_sha256") not in (
            hashlib.sha256(lf).hexdigest(),
            hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest(),
        ):
            return None
        cur_en = build_verdict_script(quote, math_findings, math_status, rule_findings, lang="en-IN")
        cur_hi = build_verdict_script(quote, math_findings, math_status, rule_findings, lang="hi-IN")
        if hashlib.sha256(cur_en.encode("utf-8")).hexdigest() != meta.get("verdict_en_sha256"):
            return None
        if hashlib.sha256(cur_hi.encode("utf-8")).hexdigest() != meta.get("verdict_hi_sha256"):
            return None
        entry = manifest.get(lang)
        if not isinstance(entry, dict):
            return None
        fname = str(entry.get("file") or "")
        if not fname or "/" in fname or "\\" in fname or ".." in fname:
            return None
        mp3_path = garage_dir / "verdicts" / fname
        if not mp3_path.is_file():
            return None
        audio_b64 = base64.b64encode(mp3_path.read_bytes()).decode("ascii")
        script = str(entry.get("script") or "").strip()
        if not script:
            return None
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return VerdictSpeakResponse(
        script=script,
        lang=lang,
        audio_base64=audio_b64,
        audio_mime="audio/mpeg",
        source="recorded_sample",
        telemetry=[
            make_event(
                "Bulbul",
                "bulbul:v4-flash",
                0,
                source="recorded_sample",
                note="Pre-recorded live Bulbul v4 Flash sample for unmodified synthetic garage quote",
            )
        ],
    )


def speak_verdict(
    quote: Quote,
    math_findings: list[MathFinding],
    math_status: MathStatus,
    rule_findings: list[RuleFinding],
    *,
    lang: SupportedLangCode = "hi-IN",
) -> VerdictSpeakResponse:
    settings = get_settings()
    events: list[TelemetryEvent] = []

    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        recorded = _recorded_garage_verdict(quote, lang, math_findings, math_status, rule_findings)
        if recorded is not None:
            return recorded

    if lang in {"en-IN", "hi-IN"}:
        script = build_verdict_script(quote, math_findings, math_status, rule_findings, lang=lang)
    else:
        # Build deterministic English verdict first, then translate via Mayura with rupee-amount guard
        en_script = build_verdict_script(quote, math_findings, math_status, rule_findings, lang="en-IN")
        script, tr_src = translate_text(
            en_script,
            lang,
            source_lang="en-IN",
            spoken_verdict=True,
            mode="formal",
            events=events,
        )
        if settings.bhaav_mode == "live" and settings.key_configured and (
            tr_src != "live" or not is_valid_tts_script(script, lang)
        ):
            # Never bill for a different language or label English audio as the requested language.
            events.append(make_event(
                "Bulbul", "bulbul:v4-flash", 0, source="abstain",
                note=f"Skipped {lang} speech because translation could not be verified",
            ))
            return VerdictSpeakResponse(
                script=en_script, lang="en-IN", source="abstain", telemetry=events,
            )

    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        events.append(
            make_event(
                "Bulbul",
                "bulbul:v4-flash",
                0,
                source="fixture",
                note="fixture verdict script (live audio requires Live Sarvam mode)",
            )
        )
        return VerdictSpeakResponse(
            script=script,
            lang=lang,
            audio_base64=None,
            audio_mime=None,
            source="fixture",
            telemetry=events,
        )

    audio_b64, audio_mime = _synthesize_tts(script, lang, quote.vendor_type, events)
    src = events[-1].source if events else "abstain"
    return VerdictSpeakResponse(
        script=script,
        lang=lang,
        audio_base64=audio_b64,
        audio_mime=audio_mime,
        source=src,
        telemetry=events,
    )
