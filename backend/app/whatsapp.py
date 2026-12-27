from __future__ import annotations

from app.math_engine import subtotal_conflicts_with_matching_total
from app.sectors import PROMPTS, SECTORS
from app.schemas import (
    MathFinding, Quote, QuoteFlag, RowFlag, RuleFinding,
    WhatsAppComposer, WhatsAppConcern, WhatsAppText,
)


def build_whatsapp_composer(
    quote: Quote,
    math_findings: list[MathFinding],
    rule_findings: list[RuleFinding],
    row_flags: list[RowFlag],
    quote_flags: list[QuoteFlag],
) -> WhatsAppComposer:
    """Build copy-ready polite WhatsApp messages in English, Hindi, and Hinglish.

    Strictly deterministic — cites ONLY exact verified figures and findings.
    """
    row_map = {r.id: r for r in quote.line_items}
    points: list[WhatsAppConcern] = []
    seen: set[str] = set()

    def add(key: str, en: str, hi: str, hinglish: str) -> None:
        if key in seen:
            return
        seen.add(key)
        points.append(WhatsAppConcern(id=key, en=en, hi=hi, hinglish=hinglish))


    settlement = quote.vendor_type == "landlord"
    duplicates: set[str] = set()
    matching_total = subtotal_conflicts_with_matching_total(quote, math_findings)
    # Keys depend on the source finding, never on prose or a translated list position.
    for f in math_findings:
        math_id = f"math:{f.code}"
        if f.row_ids:
            math_id += ":" + ":".join(sorted(f.row_ids))
        if f.code == "DOCUMENT_INCONCLUSIVE":
            add(math_id, "Could you send all pages showing credits, taxes and the final amount due?",
                "कृपया छूट, टैक्स और अंतिम देय राशि सहित सभी पन्ने भेज देंगे?",
                "Please saare pages bhej denge, credits, tax aur final payable amount ke saath?")
        elif f.code == "RATE_BASIS_INCONCLUSIVE":
            add("math:rate-basis", "Are rates per pack or per piece, and which discounts apply?",
                "दर प्रति पैक है या प्रति नग? कौन सी छूट लगी है?",
                "Rate per pack hai ya per piece? Kaun se discounts lage hain?")
        elif f.code == "ROUNDING_INCONCLUSIVE":
            add("math:rounding", "Could you confirm how each line and tax figure was rounded?",
                "कृपया पुष्टि करें कि हर लाइन और टैक्स की रकम को कैसे राउंड किया गया है?",
                "Please confirm kar dijiye ki har line aur tax amount kaise round kiya gaya hai?")
        elif f.code == "SOURCE_INCONCLUSIVE" and "math:DOCUMENT_INCONCLUSIVE" not in seen:
            add("math:source", "Could you confirm the printed subtotal, tax breakup and final payable amount?",
                "कृपया छपा हुआ सबटोटल, टैक्स का विवरण और अंतिम देय राशि की पुष्टि कर दें?",
                "Please printed subtotal, tax breakup aur final payable amount confirm kar dijiye?")
        elif f.code == "TOTAL_MISMATCH" and f.expected is not None and f.actual is not None:
            if matching_total:
                # Only the printed subtotal needs correcting. Do not dispute the matching final total.
                continue
            add(
                math_id,
                f"Please recheck the final total. The listed figures give ₹{f.expected}, but the document shows ₹{f.actual}.",
                f"कृपया कुल रकम फिर से जाँचें। हिसाब से ₹{f.expected} बनते हैं, लेकिन ₹{f.actual} लिखा है।",
                f"Final total ek baar check kar dijiye. Hisaab se ₹{f.expected} banta hai, lekin ₹{f.actual} likha hai.",
            )
        elif f.code == "TAX_RATE_MISMATCH" and f.expected is not None and f.actual is not None:
            idx = f.tax_index
            tax = quote.tax_lines[idx] if idx is not None and 0 <= idx < len(quote.tax_lines) else None
            label = " ".join(tax.label.split()) if tax else "Tax"
            rate = f" ({tax.rate_percent}%)" if tax and tax.rate_percent is not None else ""
            # Distinguish repeated labels without using the order of unrelated taxes.
            if tax is not None and idx is not None:
                occurrence = sum(" ".join(t.label.split()).casefold() == label.casefold() for t in quote.tax_lines[:idx])
                tax_key = f"{label.casefold()}:{occurrence}"
            else:
                tax_key = f"unknown:{f.expected}:{f.actual}"
            add(
                f"{math_id}:{tax_key}",
                f"Could you check {label}{rate}? The stated rate gives ₹{f.expected}, but the tax shown is ₹{f.actual}.",
                f"कृपया {label}{rate} की जाँच करें। लिखी हुई दर से ₹{f.expected} बनते हैं, लेकिन कर ₹{f.actual} लिखा है।",
                f"{label}{rate} check kar dijiye. Diye gaye rate se ₹{f.expected} banta hai, lekin tax ₹{f.actual} likha hai.",
            )
        elif f.code == "SUBTOTAL_MISMATCH" and f.expected is not None and f.actual is not None:
            add(
                math_id,
                f"Subtotal check: listed items add up to ₹{f.expected}, while subtotal shows ₹{f.actual} (difference ₹{abs(f.actual - f.expected)}).",
                f"सबटोटल की जाँच: आइटम्स का जोड़ ₹{f.expected} आता है, जबकि बिल में ₹{f.actual} लिखा है (अंतर ₹{abs(f.actual - f.expected)})।",
                f"Subtotal ek baar recheck kar lijiye — items ka total ₹{f.expected} banta hai, par bill mein ₹{f.actual} likha hai (₹{abs(f.actual - f.expected)} ka farq).",
            )
        elif f.code == "ROW_ARITHMETIC_MISMATCH" and f.expected is not None and f.actual is not None:
            desc = row_map[f.row_ids[0]].description if f.row_ids and f.row_ids[0] in row_map else "one row"
            add(
                math_id,
                f"'{desc}': qty × rate comes to ₹{f.expected}, not ₹{f.actual}.",
                f"'{desc}': मात्रा × दर के हिसाब से ₹{f.expected} बनता है, ₹{f.actual} नहीं।",
                f"'{desc}' ka qty × rate ₹{f.expected} aata hai, bill mein ₹{f.actual} likha hai.",
            )
        elif f.code == "DUPLICATE_ROW":
            duplicates.update(f.row_ids)
            item = row_map.get(f.row_ids[0]) if f.row_ids else None
            if item:
                add(
                    math_id,
                    f"‘{item.description}’ appears more than once. Could you confirm whether each entry covers separate work?",
                    f"‘{item.description}’ कई बार लिखा है। क्या हर प्रविष्टि अलग काम के लिए है?",
                    f"‘{item.description}’ ek se zyada baar dikha hai. Kya har entry alag kaam ke liye hai?",
                )
        elif f.code == "POSSIBLE_DOUBLE_GST":
            add(
                math_id,
                "Some items already mention GST included while separate GST is added below — please confirm GST isn't counted twice.",
                "कुछ आइटम में GST शामिल लिखा है और नीचे अलग से भी GST जुड़ा है — कृपया पुष्टि करें कि GST दो बार न लगा हो।",
                "Kuch items mein GST included likha hai aur neeche alag se bhi GST laga hai — ek baar confirm kar dijiye ki double GST na ho.",
            )
        elif f.code == "GROSS_ROWS_INCONCLUSIVE":
            add(
                math_id,
                "Line amounts match the GST-inclusive total while a separate GST breakup is also shown — please confirm whether the listed row prices already include GST.",
                "आइटम की राशियाँ GST सहित कुल के बराबर हैं और अलग से GST विवरण भी लिखा है — कृपया पुष्टि करें कि लिखी गई दरों में GST पहले से शामिल है या नहीं।",
                "Line amounts GST-inclusive total se match karte hain aur alag GST breakup bhi diya hai — please confirm kar dijiye ki row rates mein GST already included hai ya nahi.",
            )

    overlaps: set[str] = set()
    for rf in row_flags:
        if len(points) >= 5:
            break
        item = row_map.get(rf.row_id)
        if not item or rf.row_id in duplicates or rf.label in {"clear", "abstain", "unreadable", "uncertain", "check_negative"}:
            continue
        desc = item.description
        amt_s = f" (₹{item.amount})" if item and item.amount is not None else ""
        if rf.label in PROMPTS:
            prompt = PROMPTS[rf.label]
            prefix = f"{desc}{amt_s} — "
            add(f"row:{rf.row_id}:{rf.label}", prefix + prompt.en, prefix + prompt.hi, prefix + prompt.hinglish)
            continue
        if settlement:
            add(
                f"row:{rf.row_id}:{rf.label}",
                f"Please share the breakdown and receipt for the deduction ‘{desc}’{amt_s}.",
                f"‘{desc}’{amt_s} की कटौती का हिसाब और रसीद साझा कर दीजिए।",
                f"‘{desc}’{amt_s} ki deduction ka breakup aur receipt share kar dijiye.",
            )
        elif rf.label == "vague_lump_sum":
            add(
                f"row:{rf.row_id}:{rf.label}",
                f"Itemized breakdown for '{desc}'{amt_s}.",
                f"'{desc}'{amt_s} का अलग-अलग विवरण (ब्रेकअप)।",
                f"'{desc}'{amt_s} mein kya-kya included hai, uska itemized breakup share kar dijiye.",
            )
        elif rf.label in {"missing_spec_or_brand", "cannot_judge"}:
            add(
                f"row:{rf.row_id}:{rf.label}",
                f"Exact brand / grade / specification for '{desc}'{amt_s}.",
                f"'{desc}'{amt_s} में इस्तेमाल होने वाला ब्रांड, ग्रेड या माप (स्पेसिफिकेशन)।",
                f"'{desc}'{amt_s} ka exact brand / grade / spec (jaise OEM ya aftermarket) bata dijiye.",
            )
        elif rf.label == "possible_overlap_double_bill":
            key = desc.strip().casefold()
            if key in overlaps:
                continue
            overlaps.add(key)
            add(
                f"row:{rf.row_id}:{rf.label}",
                f"Please explain what '{desc}'{amt_s} covers and how it differs from the other charges.",
                f"कृपया बताएं कि '{desc}'{amt_s} में क्या शामिल है और यह बाकी शुल्कों से कैसे अलग है।",
                f"'{desc}'{amt_s} mein kya included hai aur ye baaki charges se kaise alag hai?",
            )

    for rule in rule_findings:
        if len(points) >= 6:
            break
        if rule.code == "GST_WITHOUT_GSTIN":
            add(
                f"rule:{rule.code}",
                "GSTIN and proper GST tax invoice breakup since GST is charged.",
                "GST लेने पर मान्य GSTIN और टैक्स इनवॉइस।",
                "GST add hai toh please valid GSTIN ke saath tax invoice share kijiyega.",
            )
        elif rule.code == "COMPOSITION_DEALER_GST":
            add(
                f"rule:{rule.code}",
                "This document mentions Composition Scheme / Bill of Supply — could you confirm why GST is charged?",
                "बिल में कंपोजिशन स्कीम / बिल ऑफ सप्लाई लिखा है — कृपया पुष्टि करें कि अलग से GST क्यों जोड़ा गया है?",
                "Bill mein Composition Scheme / Bill of Supply likha hai — please confirm kar dijiye ki alag se GST kyun add hai?",
            )
        elif rule.code == "INVALID_GSTIN":
            add(
                f"rule:{rule.code}",
                "Please recheck the printed GSTIN and share the corrected tax invoice details.",
                "कृपया बिल पर लिखा GSTIN दोबारा जाँच लें और सही टैक्स इनवॉइस विवरण साझा करें।",
                "Bill par likha GSTIN ek baar recheck kar lijiye aur corrected tax invoice share kar dijiye.",
            )
        elif rule.code == "AUTO_PARTS_GST_28_POST_SEPT2025":
            add(
                f"rule:{rule.code}",
                "GST is billed at 28% on auto components — could you check if the 18% GST rate applies to these parts?",
                "ऑटो पार्ट्स पर 28% GST जोड़ा गया है — कृपया जाँच लें कि क्या इन पुर्ज़ों पर 18% GST दर लागू होती है?",
                "Auto parts par 28% GST laga hai — ek baar check kar lenge ki kya in parts par 18% GST rate applicable hai?",
            )
        elif rule.code == "UNITEMIZED_DEPOSIT_DEDUCTION" and not settlement:
            add(
                f"rule:{rule.code}",
                "Actual contractor invoices/receipts for any move-out painting or cleaning deductions.",
                "पेंटिंग या सफाई की कटौती के लिए असली कॉन्ट्रैक्टर बिल/रसीद।",
                "Painting/cleaning deduction ke liye actual contractor invoice/receipt share kar dijiye please.",
            )

    if settlement:
        add(
            "settlement:refund",
            "Could you confirm the remaining deposit refund and expected payment date?",
            "कृपया बताएं कि जमा राशि में से कितना वापस मिलेगा और कब?",
            "Deposit se kitna refund milega aur kab tak?",
        )
        return WhatsAppComposer(
            opener=WhatsAppText(
                en="Hi, thank you for sharing the deposit settlement. Could you clarify the deductions?",
                hi="नमस्ते, जमा राशि का हिसाब भेजने के लिए धन्यवाद। कृपया कटौतियाँ स्पष्ट कर दें।",
                hinglish="Hi, deposit settlement share karne ke liye thanks. Deductions clarify kar dijiye.",
            ),
            points=points,
        )

    if quote.vendor_type in SECTORS:
        en, hi = SECTORS[quote.vendor_type]
        return WhatsAppComposer(
            opener=WhatsAppText(
                en=f"Hi, could you share the itemised breakdown for the {en}?",
                hi=f"नमस्ते, कृपया {hi} का मदवार विवरण भेज सकते हैं?",
                hinglish=f"Hi, {en} ka item-wise breakdown bhej dijiye.",
            ),
            points=points,
        )

    for qf in quote_flags:
        if len(points) >= 6:
            break
        if qf.code == "missing_warranty":
            add(
                f"term:{qf.code}",
                "Written warranty terms on parts and workmanship.",
                "पार्ट्स और काम पर लिखित वारंटी की अवधि।",
                "Parts aur kaam par kitne time ki warranty milegi, woh note kar dijiyega.",
            )
        elif qf.code == "missing_old_part_return":
            add(
                f"term:{qf.code}",
                "Confirmation that replaced old parts will be returned.",
                "बदले गए पुराने पार्ट्स वापस मिलने की पुष्टि।",
                "Kaam ke baad purane replaced parts wapas mil jayenge na?",
            )

    if not points:
        return WhatsAppComposer(opener=WhatsAppText(
            en="Hi, thank you for sharing the estimate. Could you confirm the itemized amounts and total for review?",
            hi="नमस्ते, एस्टीमेट भेजने के लिए धन्यवाद। कृपया हर मद की राशि और कुल रकम की पुष्टि कर दें।",
            hinglish="Hi, estimate bhejne ke liye thanks! Please item-wise amounts aur total confirm kar dijiye.",
        ))

    return WhatsAppComposer(
        opener=WhatsAppText(
            en="Hi, thanks for sharing the estimate. Could you clarify the following?",
            hi="नमस्ते, एस्टीमेट भेजने के लिए धन्यवाद। कृपया ये बातें स्पष्ट कर दें।",
            hinglish="Hi, estimate share karne ke liye thanks. Yeh details clear kar dijiye please.",
        ),
        points=points,
        closer=WhatsAppText(
            en="Please send the updated breakdown for review. Thank you!",
            hi="कृपया जाँच के लिए नया विवरण भेज दें। धन्यवाद!",
            hinglish="Please updated breakup share kar dijiye. Thanks!",
        ),
    )


def build_whatsapp_drafts(
    quote: Quote,
    math_findings: list[MathFinding],
    rule_findings: list[RuleFinding],
    row_flags: list[RowFlag],
    quote_flags: list[QuoteFlag],
) -> dict[str, str]:
    """Compatibility for clients requesting full, unfiltered drafts."""
    return build_whatsapp_composer(quote, math_findings, rule_findings, row_flags, quote_flags).drafts()
