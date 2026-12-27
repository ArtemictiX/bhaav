from __future__ import annotations

import json
import re
import time
from collections import Counter
from typing import Literal

from fastapi import HTTPException

from app.config import get_settings
from app.sectors import PROMPTS, SECTORS
from app.numbers import extract_currency_amounts
from app.sarvam.client import get_client, request_options, strip_json_fences
from app.schemas import MathFinding, Question, Quote, QuoteFlag, RowFlag, TelemetryEvent
from app.telemetry import make_event


LangCode = Literal["hi-IN", "en-IN"]


def template_questions(
    quote: Quote,
    math_findings: list[MathFinding],
    row_flags: list[RowFlag],
    quote_flags: list[QuoteFlag],
    *,
    lang: LangCode = "hi-IN",
) -> list[Question]:
    """Deterministic fallback questions grounded strictly in finding codes."""
    qs: list[Question] = []
    seen: set[str] = set()

    def add(question: Question) -> None:
        # Preserve the first source link. Repeated rows must not consume the
        # remaining slots before distinct tax, rounding or document checks.
        keys = {" ".join(text.split()).casefold() for text in (question.text_en, question.text_local)}
        if seen.isdisjoint(keys):
            seen.update(keys)
            qs.append(question)

    names = {item.id: item.description.strip() for item in quote.line_items}
    settlement = quote.vendor_type == "landlord"
    duplicates: set[str] = set()

    for f in math_findings:
        if len(qs) >= 3:
            break
        if f.code == "DUPLICATE_ROW" and f.row_ids:
            duplicates.update(f.row_ids)
            name = names.get(f.row_ids[0]) or "this charge"
            en = f"Could you confirm whether the repeated entries for ‘{name}’ cover separate work?"
            hi = f"‘{name}’ की कई प्रविष्टियाँ दिख रही हैं। क्या ये अलग-अलग काम के लिए हैं?"
            add(Question(row_id=f.row_ids[0], text_en=en,
                               text_local=hi if lang == "hi-IN" else en, lang=lang, source="template"))
        elif f.code == "SUBTOTAL_MISMATCH" and f.expected is not None and f.actual is not None:
            add(
                Question(
                    row_id=f.row_ids[0] if f.row_ids else None,
                    text_en=(
                        f"Could you please recheck the subtotal? The listed items add up to "
                        f"₹{f.expected}, while the subtotal shown is ₹{f.actual}."
                    ),
                    text_local=(
                        f"कृपया सबटोटल एक बार फिर देख लें? आइटम्स का जोड़ ₹{f.expected} आता है, "
                        f"जबकि बिल में सबटोटल ₹{f.actual} लिखा है।"
                    )
                    if lang == "hi-IN"
                    else (
                        f"Could you please recheck the subtotal? The listed items add up to "
                        f"₹{f.expected}, while the subtotal shown is ₹{f.actual}."
                    ),
                    lang=lang,
                    source="template",
                )
            )
        elif f.code == "ROW_ARITHMETIC_MISMATCH":
            name = names.get(f.row_ids[0]) if f.row_ids else None
            add(
                Question(
                    row_id=f.row_ids[0] if f.row_ids else None,
                    text_en=f"Could you recheck the quantity and rate for ‘{name or 'this item'}’?",
                    text_local=f"कृपया ‘{name or 'इस मद'}’ की मात्रा और दर फिर से जाँच लें?"
                    if lang == "hi-IN"
                    else f"Could you recheck the quantity and rate for ‘{name or 'this item'}’?",
                    lang=lang,
                    source="template",
                )
            )
        elif f.code == "RATE_BASIS_INCONCLUSIVE":
            en = "Are the printed rates per pack or per piece, and which line discounts apply?"
            hi = "क्या लिखी हुई दर प्रति पैक है या प्रति नग, और कौन सी छूट लागू हुई है?"
            add(Question(row_id=f.row_ids[0] if f.row_ids else None, text_en=en,
                               text_local=hi if lang == "hi-IN" else en, lang=lang, source="template"))
        elif f.code == "ROUNDING_INCONCLUSIVE":
            en = "Could you confirm how each line and tax figure was rounded?"
            hi = "कृपया पुष्टि करें कि हर लाइन और टैक्स की रकम को कैसे राउंड किया गया है?"
            add(Question(row_id=None, text_en=en,
                               text_local=hi if lang == "hi-IN" else en, lang=lang, source="template"))
        elif f.code == "SOURCE_INCONCLUSIVE":
            en = "Could you confirm the printed subtotal, tax breakup, and final payable amount?"
            hi = "कृपया छपा हुआ सबटोटल, टैक्स का विवरण और अंतिम देय राशि की पुष्टि कर दें?"
            add(Question(row_id=None, text_en=en,
                               text_local=hi if lang == "hi-IN" else en, lang=lang, source="template"))
        elif f.code == "POSSIBLE_DOUBLE_GST":
            name = names.get(f.row_ids[0]) if f.row_ids else None
            en = f"Could you confirm GST was counted only once for ‘{name}’?" if name else "Could you check the repeated GST entries?"
            hi = f"क्या ‘{name}’ पर GST सिर्फ एक बार जोड़ा गया है?" if name else "क्या आप GST की दोहराई गई प्रविष्टियाँ जाँच सकते हैं?"
            add(
                Question(
                    row_id=f.row_ids[0] if f.row_ids else None,
                    text_en=en,
                    text_local=hi if lang == "hi-IN" else en,
                    lang=lang,
                    source="template",
                )
            )

    for rf in row_flags:
        if len(qs) >= 3:
            break
        name = names.get(rf.row_id)
        if not name or rf.row_id in duplicates or rf.label in {"clear", "abstain", "unreadable", "uncertain"}:
            continue
        if rf.label in PROMPTS:
            prompt = PROMPTS[rf.label]
            add(Question(row_id=rf.row_id, text_en=f"{name} — {prompt.en}",
                               text_local=f"{name} — {prompt.hi if lang == 'hi-IN' else prompt.en}",
                               lang=lang, source="template"))
        elif settlement:
            en = f"Could you share the itemized receipt for ‘{name}’ and explain the deduction from my deposit?"
            hi = f"‘{name}’ की रसीद और मेरी जमा राशि से इस कटौती का हिसाब साझा कर सकते हैं?"
            add(Question(row_id=rf.row_id, text_en=en,
                               text_local=hi if lang == "hi-IN" else en, lang=lang, source="template"))
        elif rf.label == "vague_lump_sum":
            add(
                Question(
                    row_id=rf.row_id,
                    text_en=f"Could you share a quick breakdown of what's included in ‘{name}’?",
                    text_local=f"क्या आप बता सकते हैं कि इस आइटम (‘{name}’) में क्या-क्या शामिल है?"
                    if lang == "hi-IN"
                    else f"Could you share a quick breakdown of what's included in ‘{name}’?",
                    lang=lang,
                    source="template",
                )
            )
        elif rf.label in {"missing_spec_or_brand", "cannot_judge"}:
            add(
                Question(
                    row_id=rf.row_id,
                    text_en=f"Which brand, grade, or specification (e.g., OEM vs aftermarket) will be used for ‘{name}’?",
                    text_local=f"इसमें (‘{name}’) कौन सा ब्रांड या ग्रेड इस्तेमाल होगा (जैसे ओरिजिनल या आफ्टरमार्केट)?"
                    if lang == "hi-IN"
                    else f"Which brand, grade, or specification will be used for ‘{name}’?",
                    lang=lang,
                    source="template",
                )
            )
        elif rf.label == "possible_overlap_double_bill":
            add(
                Question(
                    row_id=rf.row_id,
                    text_en=f"Could you confirm how ‘{name}’ is separate from the general labour charge?",
                    text_local=f"क्या आप स्पष्ट कर सकते हैं कि यह (‘{name}’) सामान्य लेबर चार्ज से अलग कैसे है?"
                    if lang == "hi-IN"
                    else f"Could you confirm how ‘{name}’ is separate from the general labour charge?",
                    lang=lang,
                    source="template",
                )
            )

    if settlement:
        return qs[:3]

    for qf in quote_flags:
        if len(qs) >= 3:
            break
        if qf.code == "missing_old_part_return":
            add(
                Question(
                    row_id=None,
                    text_en="Would it be possible to return the replaced old parts once the job is done?",
                    text_local="काम पूरा होने पर क्या बदला हुआ पुराना पार्ट वापस मिल पाएगा?"
                    if lang == "hi-IN"
                    else "Would it be possible to return the replaced old parts once the job is done?",
                    lang=lang,
                    source="template",
                )
            )
        elif qf.code == "missing_warranty":
            add(
                Question(
                    row_id=None,
                    text_en="Could you note down the warranty period on parts and workmanship?",
                    text_local="क्या आप पार्ट्स और काम पर मिलने वाली वारंटी को लिखित में जोड़ सकते हैं?"
                    if lang == "hi-IN"
                    else "Could you note down the warranty period on parts and workmanship?",
                    lang=lang,
                    source="template",
                )
            )

    return qs[:3]


def generate_questions(
    quote: Quote,
    math_findings: list[MathFinding],
    row_flags: list[RowFlag],
    quote_flags: list[QuoteFlag],
    *,
    lang: LangCode = "hi-IN",
    events: list[TelemetryEvent] | None = None,
) -> list[Question]:
    settings = get_settings()
    if quote.ocr_review == "pending":
        en = "Could you send all pages with the final payable amount, discounts and tax breakdown?"
        hi = "कृपया सभी पन्ने, अंतिम देय राशि, छूट और टैक्स का विवरण भेज देंगे?"
        return [Question(text_en=en, text_local=hi if lang == "hi-IN" else en, lang=lang)]
    flagged_rows = [
        rf for rf in row_flags if rf.label not in {"clear", "unreadable", "abstain", "check_negative"}
    ]
    if not math_findings and not flagged_rows and not quote_flags:
        return []

    if quote.vendor_type in SECTORS or any(
        f.code in {
            "NEGATIVE_AMOUNT_REVIEW",
            "DISCOUNT_CONFLICT",
            "RATE_BASIS_INCONCLUSIVE",
            "ROUNDING_INCONCLUSIVE",
            "SOURCE_INCONCLUSIVE",
        }
        for f in math_findings
    ):
        return template_questions(quote, math_findings, row_flags, quote_flags, lang=lang)
    if settings.bhaav_mode == "fixture" or not settings.key_configured:
        qs = template_questions(quote, math_findings, row_flags, quote_flags, lang=lang)
        if events is not None:
            events.append(
                make_event("Sarvam 105B", settings.llm_model, 0, source="template", note="fixture/no-key template")
            )
        return qs

    row_map = {r.id: r for r in quote.line_items}
    payload = {
        "vendor_type": quote.vendor_type,
        "math_findings": [f.model_dump(mode="json") for f in math_findings],
        "flagged_rows": [
            {
                "row_id": rf.row_id,
                "description": row_map[rf.row_id].description if rf.row_id in row_map else "",
                "amount": str(row_map[rf.row_id].amount) if rf.row_id in row_map and row_map[rf.row_id].amount is not None else None,
                "flag": rf.label,
                "confidence": rf.confidence,
            }
            for rf in flagged_rows
        ],
        "quote_flags": [qf.model_dump() for qf in quote_flags],
        "local_language": lang,
    }

    system_msg = (
        "You help Indian consumers ask polite, respectful, firm diagnostic questions about an estimate or quote. "
        "STRICT RULES:\n"
        "1. Return at most 3 questions as JSON: {\"questions\": [{\"row_id\": \"r3\"|null, \"text_en\": \"...\", \"text_local\": \"...\"}]}.\n"
        "2. NEVER compute new numbers, totals, discounts, or guess fair market prices. Only cite exact figures given in the input.\n"
        "3. Tone must be courteous and fair-dealing — never accusatory or combative.\n"
        "4. If local_language is hi-IN, write text_local in natural Devanagari Hindi (English loanwords may stay in Latin or Devanagari). "
        "If en-IN, text_local should equal text_en."
    )

    system_msg += (" Use item descriptions in the spoken text. Keep row IDs only in row_id."
                   " If quoting money, use only the flagged row's exact amount once in both languages."
                   " For general questions omit money.")
    if quote.vendor_type == "landlord":
        system_msg += (" This is a rental deposit settlement. Ask for receipts and the basis of deductions."
                       " Avoid repair authorization, parts, warranty and workmanship questions.")

    flagged_ids = {rf.row_id for rf in flagged_rows}
    t0 = time.perf_counter()
    try:
        client = get_client()
        kwargs = dict(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0.2,
            max_tokens=500,
            response_format={"type": "json_object"},
        )
        # Only fall back on TypeError (SDK kwarg mismatch); never silently double-bill on HTTP/network errors.
        try:
            resp = client.chat.completions_v2(
                **kwargs,
                reasoning_effort="none",
                request_options=request_options(operation="llm", mode=settings.llm_model),
            )  # type: ignore[arg-type]
        except TypeError as exc:
            if "unexpected keyword argument 'reasoning_effort'" not in str(exc):
                raise
            resp = client.chat.completions_v2(
                **kwargs,
                request_options=request_options(operation="llm", mode=settings.llm_model, is_retry=True),
            )  # type: ignore[arg-type]

        ms = int((time.perf_counter() - t0) * 1000)
        content = resp.choices[0].message.content or "{}"  # type: ignore[union-attr]
        parsed = json.loads(strip_json_fences(content))
        raw_qs = parsed.get("questions", []) if isinstance(parsed, dict) else []
        questions: list[Question] = []
        for q in raw_qs[:3]:
            if not isinstance(q, dict):
                continue
            text_en = str(q.get("text_en") or "").strip()
            text_local = str(q.get("text_local") or text_en).strip()
            if any(re.search(rf"(?<!\w){re.escape(rid)}(?!\w)", text_en + " " + text_local)
                   for rid in row_map if rid):
                continue
            row_id = str(q["row_id"]) if q.get("row_id") else None
            if row_id and (row_id not in flagged_ids or row_id not in row_map):
                continue
            # A valid figure from another row can still mislead. Quote-level
            # arithmetic belongs in the deterministic copy, never free-form prose.
            amounts = extract_currency_amounts(text_en, strict=True)
            if Counter(amounts) != Counter(extract_currency_amounts(text_local, strict=True)):
                continue
            if amounts and (not row_id or amounts != [row_map[row_id].amount]):
                continue
            if not text_en:
                continue
            questions.append(
                Question(
                    row_id=row_id,
                    text_en=text_en,
                    text_local=text_local,
                    lang=lang,
                    source="sarvam-105b",
                )
            )
        if not questions:
            raise ValueError("LLM returned empty questions list")
        usage = getattr(resp, "usage", None)
        if events is not None:
            events.append(
                make_event(
                    "Sarvam 105B",
                    settings.llm_model,
                    ms,
                    source="live",
                    input_tokens=getattr(usage, "prompt_tokens", None),
                    output_tokens=getattr(usage, "completion_tokens", None),
                )
            )
        return questions
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "Sarvam 105B",
                    settings.llm_model,
                    ms,
                    source="template",
                    note="daily provider budget reached; used template questions",
                )
            )
        return template_questions(quote, math_findings, row_flags, quote_flags, lang=lang)
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        if events is not None:
            events.append(
                make_event(
                    "Sarvam 105B",
                    settings.llm_model,
                    ms,
                    source="template",
                    note=f"LLM failed ({type(exc).__name__}); used template questions",
                )
            )
        return template_questions(quote, math_findings, row_flags, quote_flags, lang=lang)
