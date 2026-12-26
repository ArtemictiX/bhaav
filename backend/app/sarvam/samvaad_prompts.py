"""Only authored phrases leave the practice desk. Never interpolate OCR or personal details."""
from typing import Literal

from pydantic import BaseModel

Language = Literal["English", "Hindi", "Hinglish"]
Sector = Literal["garage", "landlord", "contractor", "hospital", "import", "export", "general",
                 "electrician", "home_service", "pharmacy", "retail", "electronics", "lab", "caterer"]
LANGUAGES = ("English", "Hindi", "Hinglish")

# Each pair is a customer question and a possible desk response, in three speaking styles.
GENERAL = [
    (("Could you walk me through this charge?", "यह खर्च कैसे बना, थोड़ा समझाएँगे?", "ये charge कैसे बना, थोड़ा समझाएँगे?"),
     ("Sure. Which part would you like me to explain?", "जी, बिल में किस खर्च की बात कर रहे हैं?", "जी, bill में किस charge की बात कर रहे हैं?")),
    (("Could you check the calculation again?", "एक बार फिर हिसाब देख लेंगे?", "एक बार calculation फिर check कर लेंगे?"),
     ("Let me check the entries against the bill.", "चलिए, बिल का हिसाब फिर से मिला लेते हैं।", "चलिए, bill की entries फिर से check कर लेते हैं।")),
    (("Can I get that in writing before I pay?", "भुगतान से पहले ये लिखकर मिल सकता है?", "Payment से पहले ये लिखकर मिल सकता है?"),
     ("I can send the breakdown for you to check.", "जी, पूरा हिसाब लिखकर दे सकती हूँ।", "जी, मैं आपको written breakup दे सकती हूँ।")),
    (("Could you show me who requested the extra work?", "अलग से काम करने को किसने कहा था, दिखा सकते हैं?", "Extra काम के लिए किसने कहा था, दिखा देंगे?"),
     ("I'll ask the service team for the work order.", "मैं काम करने वाली टीम से पर्ची माँगती हूँ।", "मैं service team से work order माँगती हूँ।")),
    (("When can I expect it to be ready?", "ये कब तक तैयार होगा?", "ये कब तक ready होगा?"),
     ("Let me check the timing with the team.", "मैं टीम से समय पूछकर बताती हूँ।", "मैं team से timing पूछ लेती हूँ।")),
    (("Could you check with the team that added it and send me the details here?",
      "जिस टीम ने ये खर्च जोड़ा, उससे पूछकर मुझे यहीं बता देंगे?",
      "जिस team ने ये charge add किया, उनसे check करके मुझे यहीं बता देंगे?"),
     ("I have the bill here. I'll need to check the original request with them.",
      "मेरे पास अभी बिल है। उनसे पहले वाली पर्ची मिलानी पड़ेगी।",
      "मेरे पास अभी bill है। उनसे original request match करनी पड़ेगी।")),
]
SECTOR = {
    "general": (
        ("What exactly does this fee cover?", "इस शुल्क में क्या शामिल है?", "इस charge में क्या included है?"),
        ("Let me check what's included in that fee.", "मैं देखती हूँ इस खर्च में क्या शामिल है।", "मैं देखती हूँ इस charge में क्या included है।")),
    "electrician": (
        ("Does the fitting price include the visit?", "क्या लगाने के खर्च में आने का किराया शामिल है?", "Fitting में visit charge included है क्या?"),
        ("I'll check the electrician's job sheet.", "मैं बिजली के काम की पर्ची देखती हूँ।", "मैं electrician की job sheet check करती हूँ।")),
    "pharmacy": (
        ("Could you check the pack size and quantity billed?", "पैक का आकार और बिल में गिनी मात्रा जाँच लेंगे?", "Pack size और billed quantity check कर देंगे?"),
        ("Let me compare the packs with the invoice.", "मैं पैकेट और बिल मिलाकर देखती हूँ।", "मैं packs को bill से match करती हूँ।")),
    "electronics": (
        ("Does the repair include the replacement part?", "क्या मरम्मत में नया पुर्ज़ा शामिल है?", "Repair में replacement part included है?"),
        ("Let me check the parts list.", "मैं पुर्ज़ों की सूची देखती हूँ।", "मैं parts list देखती हूँ।")),
    "home_service": (
        ("Is the inspection included in the service fee?", "क्या जाँच का खर्च सेवा शुल्क में शामिल है?", "Service fee में inspection included है क्या?"),
        ("I'll check the booking details.", "मैं बुकिंग का विवरण देखती हूँ।", "मैं booking details check कर लेती हूँ।")),
    "retail": (
        ("Can we match these quantities to the receipt?", "सामान की मात्रा रसीद से मिला लेंगे?", "Quantity को receipt से match कर लेंगे?"),
        ("Let's check the items together.", "चलिए सामान साथ में जाँच लेते हैं।", "आइए items साथ में check कर लेते हैं।")),
    "lab": (
        ("Does the package include sample collection?", "क्या नमूना लेने का खर्च पैकेज में है?", "Sample collection package में included है?"),
        ("I'll check the package details.", "मैं पैकेज का विवरण देखती हूँ।", "मैं package details check करती हूँ।")),
    "caterer": (
        ("How was the plate count recorded?", "प्लेटों की गिनती कैसे दर्ज की गई?", "Plate count कैसे record किया गया?"),
        ("Let me check the service record.", "मैं सेवा की पर्ची देखती हूँ।", "मैं service record देखती हूँ।")),
    "garage": (
        ("Is fitting already included in labour?", "क्या फिटिंग का खर्च मज़दूरी में शामिल है?", "Fitting का charge labour में included है क्या?"),
        ("Let me check the job card for that.", "मैं काम की पर्ची देखकर बताती हूँ।", "मैं job card देखकर बताती हूँ।")),
    "landlord": (
        ("Could you share the receipts for the deductions?", "कटौती की रसीदें भेज सकते हैं?", "Deductions की receipts मिल सकती हैं?"),
        ("I'll check which receipts I have.", "मैं देखती हूँ कौन सी रसीदें हैं।", "मैं check करती हूँ कौन सी receipts हैं।")),
    "contractor": (
        ("Which area and rate did you use?", "कितने क्षेत्र का कौन सा भाव लगाया है?", "कितने area पर कौन सा rate लगाया है?"),
        ("Let me pull up the measurements.", "मैं नाप देखकर बताती हूँ।", "मैं measurements देखकर बताती हूँ।")),
    "hospital": (
        ("Which charges fall outside the package?", "पैकेज के बाहर के खर्च कौन से हैं?", "Package में कौन से charges included नहीं हैं?"),
        ("I'll check the package exclusions with billing.", "मैं बिल विभाग से अलग खर्च की सूची पूछती हूँ।", "मैं billing से exclusions की list पूछती हूँ।")),
    "import": (
        ("Which storage days were free?", "भंडारण के किन दिनों का शुल्क नहीं था?", "Storage के कौन से days free थे?"),
        ("I'll check the dates on the storage note.", "मैं भंडारण की तारीखें देखती हूँ।", "मैं storage की dates check करती हूँ।")),
    "export": (
        ("Does the freight quote include terminal handling?", "क्या भाड़े में टर्मिनल का खर्च शामिल है?", "Freight में terminal handling included है क्या?"),
        ("I'll check what the freight quote includes.", "मैं देखती हूँ भाड़े में क्या शामिल है।", "मैं freight quote में inclusions check करती हूँ।")),
}
DISCLOSURE = (
    "I'm BHAAV Sahaayak, an AI assistant. We're practising a billing conversation.",
    "मैं भाव सहायक हूँ, एक एआई सहायक। हम बिल पर बात करने का अभ्यास कर रहे हैं।",
    "मैं भाव सहायक हूँ, एक AI assistant। हम billing की बात practice कर रहे हैं।",
)
CLARIFY = (
    "Sorry, could you say that again?", "माफ़ कीजिए, फिर से कहेंगे?", "Sorry, एक बार फिर कहेंगे?",
)


class Scenario(BaseModel, extra="forbid"):
    sector: Sector
    language: Language
    play: Literal["customer", "desk"]
    topic: Literal["sector", "explain", "check", "written", "change", "timing", "handover"] = "sector"


TOPICS = ("sector", "explain", "check", "written", "change", "timing", "handover")

# Spoken follow-ups allow acknowledgement, repair, pushback and a graceful stop.
FOLLOW_UPS = {
    "customer": [
        ("I understand. Could we go through it together?", "जी, समझ गई। साथ में हिसाब देख लें?", "ठीक है, साथ में check कर लें?"),
        ("Sorry, I meant the charge we were just discussing.", "मेरा मतलब उसी खर्च से था जिसकी अभी बात हुई।", "मेरा मतलब उसी charge से था जिसकी अभी बात हुई।"),
        ("Could you show me where that's written?", "ये कहाँ लिखा है, दिखा देंगे?", "ये bill में कहाँ लिखा है, दिखा देंगे?"),
        ("Thanks, I'll check the revised bill.", "धन्यवाद, मैं संशोधित बिल देख लूँगी।", "Thanks, मैं revised bill देख लूँगी।"),
    ],
    "desk": [
        ("Let me check the breakdown for you.", "जी, मैं खर्च का ब्यौरा देखती हूँ।", "जी, एक मिनट। मैं breakup check करती हूँ।"),
        ("I can't confirm that without checking the paperwork.", "कागज़ देखे बिना पक्का नहीं कह सकती।", "Documents देखे बिना confirm नहीं कर सकती।"),
        ("Sorry, go ahead. I'm listening.", "जी बोलिए, मैं सुन रही हूँ।", "Sorry, आप बोलिए। मैं सुन रही हूँ।"),
        ("Of course. Please check the written bill first.", "बिल्कुल। पहले लिखित बिल देख लीजिए।", "बिल्कुल। पहले written bill check कर लीजिए।"),
    ],
}


def phrases(scene: Scenario) -> dict:
    index = LANGUAGES.index(scene.language)
    pairs = [SECTOR[scene.sector], *GENERAL]
    if scene.sector == "landlord":
        pairs[TOPICS.index("handover")] = (
            ("Could we match the deductions with the move-out inspection?", "कटौती को मकान छोड़ते समय की जाँच से मिला लें?", "Deductions को move-out inspection से match कर लें?"),
            ("I'll check the inspection notes.", "मैं जाँच की पर्ची देखती हूँ।", "मैं inspection notes देख लेती हूँ।"))
    if scene.sector in {"retail", "pharmacy", "caterer"}:
        pairs[TOPICS.index("change")] = (
            ("Could we check this extra item against my order?", "क्या इस अतिरिक्त सामान को मेरे ऑर्डर से मिला लेंगे?", "ये extra item मेरे order से match कर लेंगे?"),
            ("Let me compare the order with the bill.", "मैं ऑर्डर और बिल मिला लेती हूँ।", "मैं order और bill match कर लेती हूँ।"))
    elif scene.sector in {"hospital", "lab"}:
        pairs[TOPICS.index("change")] = (
            ("Could billing check where this extra charge came from?", "बिल बनाने वाली टीम बता सकती है ये अलग शुल्क कहाँ से आया?", "Billing team check कर सकती है ये extra charge कहाँ से आया?"),
            ("Let me ask the department for the billing entry.", "मैं विभाग से पूछती हूँ कि ये खर्च किस बात का है।", "मैं department से billing entry पूछ लेती हूँ।"))
    return {
        "intro": DISCLOSURE[index],
        "clarify": CLARIFY[index],
        "lines": [{"topic": key, "customer": ask[index], "desk": reply[index]}
                  for key, (ask, reply) in zip(TOPICS, pairs, strict=True)],
    }


def briefing(scene: Scenario) -> dict[str, str]:
    book = phrases(scene)
    role = "desk" if scene.play == "customer" else "customer"
    if role == "desk" and scene.sector == "hospital":
        label = "hospital billing desk"
    elif role == "desk" and scene.sector in {"pharmacy", "lab", "retail"}:
        label = "billing desk"
    elif role == "desk" and scene.sector == "landlord":
        label = "landlord"
    else:
        label = "vendor" if role == "desk" else role
    lines = book["lines"]
    return {
        "sector": scene.sector,
        "practice_role": label,
        "speaking_style": scene.language,
        "topic": lines[TOPICS.index(scene.topic)]["customer"],
        "opening": book["intro"],
        "allowed_replies": "\n".join([row[role] for row in lines] +
                                     [text[LANGUAGES.index(scene.language)] for text in FOLLOW_UPS[role]] +
                                     [book["clarify"]]),
    }
