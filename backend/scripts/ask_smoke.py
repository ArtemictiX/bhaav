"""Explicit, bounded paid Ask probe. Synthetic prompts and in-memory audio only."""
import argparse
import base64
from decimal import Decimal
import sys
from time import monotonic

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.numbers import extract_currency_amounts
from app.ratelimit import current_spend_paise

QUESTIONS = {
    "en-IN": "Why doesn't the sum of my charges match the printed total?",
    "hi-IN": "बिल की रकम और सामान के जोड़ में अंतर क्यों है?",
    "hinglish": "Bill ka total aur items ka sum match nahi kar rahe, kya check karun?",
    "bn-IN": "বিলের মোট টাকার সঙ্গে যোগফল মিলছে না কেন?",
    "ta-IN": "பில் மொத்தமும் கூட்டுத்தொகையும் ஏன் பொருந்தவில்லை?",
    "te-IN": "బిల్లు మొత్తం, విడిగా కలిపిన మొత్తం ఎందుకు సరిపోలడం లేదు?",
    "mr-IN": "बिलाची एकूण रक्कम आणि बेरीज का जुळत नाही?",
    "gu-IN": "બિલની કુલ રકમ અને સરવાળો કેમ મળતા નથી?",
    "kn-IN": "ಬಿಲ್ಲಿನ ಒಟ್ಟು ಮೊತ್ತ ಮತ್ತು ಕೂಡಿದ ಮೊತ್ತ ಏಕೆ ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ?",
    "ml-IN": "ബില്ലിലെ മൊത്തവും കൂട്ടിയ തുകയും എന്തുകൊണ്ട് പൊരുത്തപ്പെടുന്നില്ല?",
    "pa-IN": "ਬਿੱਲ ਦੀ ਕੁੱਲ ਰਕਮ ਅਤੇ ਜੋੜ ਕਿਉਂ ਨਹੀਂ ਮਿਲਦੇ?",
    "od-IN": "ବିଲ୍‌ର ମୋଟ ଟଙ୍କା ଓ ଯୋଗଫଳ କାହିଁକି ମିଶୁନାହିଁ?",
}


def verified_echo(lang, decoded):
    expected = "hi-IN" if lang == "hinglish" else lang
    if decoded.get("language_code") != expected:
        return False
    words = decoded["transcript"].casefold()
    if expected == "en-IN":
        words = words.replace("four hundred rupees", "₹400")
    return extract_currency_amounts(words) == [Decimal("400")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("languages", nargs="+", choices=list(QUESTIONS))
    parser.add_argument("--live", action="store_true")
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--speech-only", action="store_true")
    subset.add_argument("--intent-only", action="store_true")
    parser.add_argument("--max-calls", type=int, required=True)
    parser.add_argument("--max-paise", type=int, required=True)
    args = parser.parse_args()
    settings = get_settings()
    n = len(args.languages)
    calls = 1 if args.intent_only else 2 if args.speech_only else 3
    if n != len(set(args.languages)) or args.max_calls != n * calls:
        parser.error("Use unique languages and exact call count")
    if not 0 < args.max_paise <= n * 120:
        parser.error("Set a positive ceiling up to 120 paise per mode")
    if not args.live or settings.bhaav_mode != "live" or not settings.key_configured:
        parser.error("Requires --live and a configured local live environment")
    if settings.spend_store_url or settings.provider_call_ledger:
        parser.error("Use isolated local settings")
    settings.max_daily_provider_calls = min(settings.max_daily_provider_calls, args.max_calls)
    if settings.max_daily_spend_paise is None or settings.max_daily_spend_paise > args.max_paise:
        settings.max_daily_spend_paise = args.max_paise
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    client = TestClient(app, raise_server_exceptions=False)
    failures = echoes = 0

    def post(path, **kwargs):
        start = monotonic()
        response = client.post("/api/" + path, follow_redirects=False, **kwargs)
        print(path, response.status_code, round((monotonic()-start)*1000), "ms", end=" ", flush=True)
        if response.status_code != 200:
            raise SystemExit("Stopped on HTTP failure")
        return response.json()

    for lang in args.languages:
        print(lang, end=" ", flush=True)
        if not args.speech_only:
            route = post("ask/intent", json=dict(lang=lang, question=QUESTIONS[lang],
                         page="review", state="difference", previous="check"))
            print(route["source"], route["topic"], end=" ", flush=True)
            if route["source"] != "105b":
                raise SystemExit("Classifier unavailable")
            failures += route["topic"] != "check"
            if args.intent_only:
                print()
                continue
        audio = post("ask/speak", json=dict(lang=lang, phrase=5, gap="400.00"))
        if not audio.get("audio_base64"):
            raise SystemExit("Speech unavailable")
        clip = base64.b64decode(audio["audio_base64"], validate=True)
        if len(clip) < 1000 or len(clip) > 1000000:
            raise SystemExit("Unexpected clip size")
        decoded = post("rehearse/transcribe", files={"file": ("test.mp3", clip, "audio/mpeg")})
        if decoded["source"] != "live" or not decoded["transcript"].strip():
            raise SystemExit("No live transcript")
        print(decoded["language_code"], decoded["transcript"][:200], flush=True)
        echoes += not verified_echo(lang, decoded)
    print("Routing mismatches:", failures, "Echo mismatches:", echoes,
          "Reserved paise (not invoice):", current_spend_paise())
    return int(bool(failures or echoes))


if __name__ == "__main__":
    raise SystemExit(main())
