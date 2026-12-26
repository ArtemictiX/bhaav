"""Billing questions grounded in visible labels, never in treatment or tariff assumptions."""
import re

from app.math_engine import is_ambiguous_negative_item
from app.schemas import LineItem, Quote, WhatsAppText, VendorType

SECTORS = {
    "general": ("bill", "बिल"),
    "electrician": ("electrical work", "बिजली के काम"),
    "pharmacy": ("pharmacy bill", "दवा के बिल"),
    "electronics": ("repair bill", "मरम्मत के बिल"),
    "home_service": ("service visit", "सर्विस के बिल"),
    "retail": ("purchase", "खरीद के बिल"),
    "lab": ("lab bill", "जाँच के बिल"),
    "caterer": ("catering bill", "खानपान के बिल"),
    "hospital": ("hospital bill", "अस्पताल का बिल"),
    "import": ("import bill", "आयात बिल"),
    "export": ("export bill", "निर्यात बिल"),
}

PROMPTS = {
    "service_scope": WhatsAppText(
        en="What work does this fee cover? Is it already included elsewhere?",
        hi="इस शुल्क में क्या काम शामिल है? क्या यह किसी और मद में पहले से जुड़ा है?",
        hinglish="Is fee mein kya kaam included hai? Kahin aur bhi charge hua hai kya?",
    ),
    "unit_basis": WhatsAppText(
        en="Please show the quantity, unit size and price per unit.",
        hi="कृपया मात्रा, इकाई का आकार और प्रति इकाई दाम बताइए।",
        hinglish="Quantity, pack size aur unit price bata dijiye.",
    ),
    "parts_scope": WhatsAppText(
        en="Please separate parts, labour and the visit fee. Which are included?",
        hi="सामान, मज़दूरी और आने का खर्च अलग लिखें। क्या पहले से शामिल है?",
        hinglish="Parts, labour aur visit fee alag bata dijiye. Kya pehle se included hai?",
    ),
    "package_scope": WhatsAppText(
        en="Which services and supplies are included in the package? Please list exclusions.",
        hi="पैकेज में कौन सी सेवाएँ और सामग्री शामिल हैं? बाहर की मदें अलग से बताइए।",
        hinglish="Package mein kya included hai aur kya alag se bill hoga? List bhej dijiye.",
    ),
    "separate_charge": WhatsAppText(
        en="Is this separate charge outside the package? Please show the relevant exclusion.",
        hi="क्या यह अलग शुल्क पैकेज से बाहर है? कृपया संबंधित शर्त दिखाएँ।",
        hinglish="Kya ye charge package se alag hai? Exclusion dikha dijiye.",
    ),
    "room_days": WhatsAppText(
        en="Please show the billed days and the room rate for each day.",
        hi="कृपया कमरे के लिए गिने गए दिन और हर दिन का किराया बताइए।",
        hinglish="Room ke billed days aur har din ka rate bata dijiye.",
    ),
    "itemisation": WhatsAppText(
        en="Please list the individual charges with quantities and unit prices.",
        hi="कृपया हर मद की मात्रा और प्रति इकाई कीमत बताइए।",
        hinglish="Har item ki quantity aur unit price bhej dijiye.",
    ),
    "freight_basis": WhatsAppText(
        en="Which weight or volume was billed, at what rate, and which parts of the journey are included?",
        hi="किस वजन या आयतन पर किस दर से भाड़ा लगा? यात्रा का कौन सा हिस्सा शामिल है?",
        hinglish="Freight kis weight ya volume aur rate par laga? Kaunsa route included hai?",
    ),
    "free_days": WhatsAppText(
        en="Please show the chargeable dates, free days allowed and daily rate.",
        hi="कृपया शुल्क वाली तारीखें, छूट के दिन और दैनिक दर बताइए।",
        hinglish="Chargeable dates, allowed free days aur daily rate bata dijiye.",
    ),
    "duty_proof": WhatsAppText(
        en="Please share the duty calculation and payment receipt separately from the agent fee.",
        hi="कृपया एजेंट की फीस से अलग सीमा शुल्क की गणना और भुगतान रसीद भेजें।",
        hinglish="Agent fee se alag duty calculation aur payment receipt bhej dijiye.",
    ),
    "origin_fees": WhatsAppText(
        en="Which origin charges are included in the freight quote? Please show any separate terminal fees.",
        hi="भाड़े में प्रस्थान स्थल के कौन से खर्च शामिल हैं? अलग टर्मिनल शुल्क दिखाएँ।",
        hinglish="Freight mein kaun se origin charges included hain? Terminal fees alag se dikha dijiye.",
    ),
}


# One distinctive signal is enough. Generic words such as job card, labour, service, GST,
# parts, room, freight or delivery alone do not establish an industry or direction.
_SIGNALS: dict[VendorType, str] = {
    "garage": r"clutch|brake pads?|engine oil|wheel alignment|car repair|bike service|गाड़ी|क्लच",
    "hospital": r"hospital|icu|inpatient|ward charges?|nursing|operation theatre|अस्पताल|भर्ती",
    "landlord": r"security deposit|move[- ]out|rent deduction|tenant|किरायेदार|मकान मालिक",
    "contractor": r"wall putty|house painting|waterproofing|civil work|plastering|पुताई|प्लास्टर",
    "electrician": r"electrician|electrical (?:work|repair|wiring)|house wiring|rewiring|mcb|switchboard|वायरिंग|इलेक्ट्रीशियन",
    "electronics": r"screen replacement|display replacement|charging port|motherboard|laptop repair|phone repair|मोबाइल रिपेयर",
    "home_service": r"plumb(?:er|ing)|ac service|geyser repair|pest control|tap repair|प्लंबर",
    "pharmacy": r"pharmacy|chemist|medicine strip|tablet strip|capsules?|दवाइयाँ|दवाइयां|दवा की पट्टी",
    "lab": r"pathology|blood test|cbc test|diagnostic lab|खून की जाँच",
    "caterer": r"catering|caterer|buffet|per plate|कैटरिंग",
    "retail": r"supermarket|grocery|groceries|kirana|किराना",
    "import": r"import(?:s|ed)?|bill of entry|आयात",
    "export": r"export(?:s|ed)?(?!\s+credit\s+insurance)|shipping bill|निर्यात",
}


_PATTERNS = {k: re.compile(rf"(?<!\w)(?:{v})(?!\w)", re.I) for k, v in _SIGNALS.items()}


def has_trade_signal(texts: list[str]) -> bool:
    # Mixed labels can suppress sector-specific advice, never the explicit INR requirement.
    return any(_PATTERNS[k].search(s) for k in ("import", "export") for s in texts)


def detect_sector(texts: list[str]) -> tuple[VendorType, str]:
    hits = {sector for sector, pattern in _PATTERNS.items() if any(map(pattern.search, texts))}
    if len(hits) == 1:
        return hits.pop(), "Detected from the document or item labels."
    if hits:
        return "general", "Mixed bill types. Using general checks."
    return "general", "No distinctive bill type. Using general checks."


def resolve_sector(quote: Quote) -> tuple[Quote, str | None]:
    if quote.vendor_type != "other":
        return quote, None
    sector, reason = detect_sector([quote.document_type, *(
        row.description for row in quote.line_items
        if row.readable and row.item_type not in {"tax", "discount"} and not is_ambiguous_negative_item(row)
    )])
    return quote.model_copy(update={"vendor_type": sector}), reason


def sector_checks(quote: Quote) -> dict[str, str]:
    """Return one focused request per eligible row. Never infer a duplicate from a label."""
    rows = [r for r in quote.line_items if r.item_type not in {"discount", "tax"}
            and r.readable and r.amount is not None and not is_ambiguous_negative_item(r)]
    package = re.compile(r"\b(package|bundle|bundled)\b|पैकेज", re.I)
    package_rows = {r.id for r in rows if package.search(r.description)
                    and not re.search(r"\b(outside|excluded|non[- ]?package|no package)\b", r.description, re.I)}
    result = {}
    for row in rows:
        key = _check(row, quote.vendor_type, bool(package_rows), row.id in package_rows)
        if key and (quote.vendor_type in SECTORS or key == "service_scope"):
            result[row.id] = key
    return result


def _check(row: LineItem, sector: str, has_package: bool, package_row: bool) -> str | None:
    text = row.description.casefold()
    lacks_basis = row.quantity is None or row.rate is None
    if sector == "hospital":
        if package_row:
            return "package_scope"
        if re.search(r"\b(room|bed|icu|ward)\b|कमरा|कमरे", text) and lacks_basis:
            return "room_days"
        if re.search(r"\b(room|bed|nursing|theatre|ot|lab|tests?|consumables?|supplies|pharmacy)\b|नर्सिंग", text):
            if has_package and not re.search(r"\b(excluded|outside|non[- ]?package)\b", text):
                return "separate_charge"
            if lacks_basis:
                return "itemisation"
    elif sector in {"import", "export"}:
        if re.search(r"\b(demurrage|detention|storage|warehousing)\b", text):
            return "free_days"
        if re.search(r"\b(customs? duty|bcd|import duty|export duty)\b|सीमा शुल्क", text):
            return "duty_proof"
        if sector == "export" and re.search(r"\b(terminal|thc|origin|port handling)\b", text):
            return "origin_fees"
        if re.search(r"\b(freight|carriage|haulage)\b|भाड़ा", text) and lacks_basis:
            return "freight_basis"
        if re.search(r"\b(handling|clearance|documentation|agency|surcharge)\b", text) and lacks_basis:
            return "itemisation"
    elif sector in {"electrician", "electronics", "home_service"} and re.search(
        r"\b(labou?r|fitting|visit|installation|repair|diagnos\w*|inspection)\b|मज़दूरी|मरम्मत", text
    ):
        return "parts_scope"
    if re.search(r"\b(?:service|convenience|handling|processing|admin|additional|extra|visit|inspection|platform)\s*(?:fees?|charges?|costs?)\b|सेवा शुल्क|अन्य शुल्क", text):
        return "service_scope"
    if sector in {"pharmacy", "retail", "caterer"} and lacks_basis:
        return "unit_basis"
    if re.search(r"\b(misc|miscellaneous|other charges|lump sum|sundries|extras)\b", text):
        return "itemisation"
    return None
