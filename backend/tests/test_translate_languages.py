from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.sarvam import rehearse as r_mod
from app.sarvam import translate as t_mod
from app.sarvam.translate import SUPPORTED_LANGUAGES, translate_text
from app.schemas import Quote
from app.telemetry import make_event


def test_ten_indian_languages_registered_with_verified_speakers():
    codes = [lang["code"] for lang in SUPPORTED_LANGUAGES]
    indian = [c for c in codes if c != "en-IN"]
    assert len(indian) == 10
    assert set(indian) == {
        "hi-IN", "bn-IN", "ta-IN", "te-IN", "mr-IN",
        "gu-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN",
    }
    for code in codes:
        assert code in r_mod.V4_SPEAKERS
        assert "default" in r_mod.V4_SPEAKERS[code]
    # Odia uses od-IN language code with _or_ speaker prefix per sarvamai SDK
    assert r_mod.V4_SPEAKERS["od-IN"]["default"] == "ashis_or_customer"


def test_languages_endpoint_and_mayura_cost_estimate():
    client = TestClient(app)
    res = client.get("/api/languages")
    assert res.status_code == 200
    assert len(res.json()) == 11
    ev = make_event("Mayura Translate", "mayura:v1", 120, source="live", chars=200)
    assert ev.est_cost_inr == 1.0


def test_translate_preserves_rupee_amounts_and_rejects_numeric_drift(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")

    src_text = "On this ₹18880 estimate, we found a ₹400 arithmetic discrepancy."

    class GoodTranslate:
        def translate(self, **kwargs):
            return SimpleNamespace(translated_text="এই ₹18880 এস্টিমেটে ₹400 গণনার পার্থক্য পাওয়া গেছে।")

    monkeypatch.setattr(t_mod, "get_client", lambda: SimpleNamespace(text=GoodTranslate()))
    events: list = []
    out, src = translate_text(src_text, "bn-IN", events=events)
    assert src == "live"
    assert "₹18880" in out and "₹400" in out
    assert events and events[0].model == "mayura:v1"

    class DriftedTranslate:
        def translate(self, **kwargs):
            # Corrupts ₹400 -> ₹4000: must be rejected!
            return SimpleNamespace(translated_text="এই ₹18880 এস্টিমেটে ₹4000 পার্থক্য পাওয়া গেছে।")

    monkeypatch.setattr(t_mod, "get_client", lambda: SimpleNamespace(text=DriftedTranslate()))
    events2: list = []
    out2, src2 = translate_text(src_text, "bn-IN", events=events2)
    assert src2 == "abstain"
    assert out2 == src_text
    assert any("altered rupee amounts" in (e.note or "") for e in events2)


def test_translate_draft_endpoint_and_multilingual_verdict_speak(monkeypatch):
    client = TestClient(app)
    # Fixture mode returns clean verified fallback without calling Sarvam
    r = client.post(
        "/api/translate-draft",
        json={"text": "Please check the ₹400 subtotal mismatch.", "target_lang": "ta-IN"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["target_lang"] == "ta-IN"
    assert body["source"] == "fixture"
    assert "₹400" in body["translated_text"]

    # Verdict speak accepts any of the 10 Indian languages
    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()
    rv = client.post("/api/verdict/speak", json={"quote": sample["quote"], "lang": "te-IN"})
    assert rv.status_code == 200
    assert rv.json()["lang"] == "te-IN"
    assert "400" in rv.json()["script"]


def test_script_validator_across_indic_scripts():
    assert r_mod.is_valid_tts_script("এই ₹400 পার্থক্য যাচাই করুন", "bn-IN") is True
    assert r_mod.is_valid_tts_script("Please check this in Bengali", "bn-IN") is False
    assert r_mod.is_valid_tts_script("இந்த ₹400 வேறுபாட்டை சரிபார்க்கவும்", "ta-IN") is True
    assert r_mod.is_valid_tts_script("Please check this in Tamil", "ta-IN") is False


def test_currency_extractor_recognizes_native_indic_rupee_words():
    from decimal import Decimal
    from app.numbers import extract_currency_amounts

    assert extract_currency_amounts("মোট 18,880 টাকা এবং 400 টাকা পার্থক্য") == [
        Decimal("18880.00"),
        Decimal("400.00"),
    ]
    assert extract_currency_amounts("மொத்தம் ரூ. 18,880 மற்றும் 400 ரூபாய்") == [
        Decimal("18880.00"),
        Decimal("400.00"),
    ]
    assert extract_currency_amounts("ମୋଟ ₹18,880 ଟଙ୍କା ₹400 ଟଙ୍କା ଭିନ୍ନ") == [
        Decimal("18880.00"),
        Decimal("400.00"),
    ]
    # Agglutinative case suffixes (Bengali টাকার, Tamil ரூபாய்க்கு) + SOV clause order
    assert extract_currency_amounts("400 টাকার পার্থক্য 18,880 টাকার মোট থেকে") == [
        Decimal("400.00"),
        Decimal("18880.00"),
    ]
    assert extract_currency_amounts("400 ரூபாய்க்கு வித்தியாசம் 18,880 ரூபாயில்") == [
        Decimal("400.00"),
        Decimal("18880.00"),
    ]


def test_translate_allows_sov_clause_reordering_with_exact_rupee_multiset(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")

    class ReorderedTranslate:
        def translate(self, **kwargs):
            return SimpleNamespace(translated_text="400 টাকার পার্থক্য 18,880 টাকার মোট থেকে।")

    monkeypatch.setattr(t_mod, "get_client", lambda: SimpleNamespace(text=ReorderedTranslate()))
    out, src = translate_text("Total ₹18,880 differs by ₹400.", "bn-IN")
    assert src == "live"
    assert "400" in out and "18,880" in out


@pytest.fixture
def offline_sdk(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "mock-only")
    monkeypatch.setattr(settings, "translate_model", "mayura:v1")
    sdk = Mock()
    monkeypatch.setattr(t_mod, "get_client", lambda: sdk)
    monkeypatch.setattr(r_mod, "get_client", lambda: sdk)
    return sdk


@pytest.mark.parametrize(("lang", "word"), [
    ("hi-IN", "रुपये"), ("mr-IN", "रुपये"), ("bn-IN", "টাকার"), ("ta-IN", "ரூபாய்க்கு"),
    ("te-IN", "రూపాయలు"), ("gu-IN", "રૂપિયા"), ("kn-IN", "ರೂಪಾಯಿ"), ("ml-IN", "രൂപ"),
    ("pa-IN", "ਰੁਪਏ"), ("od-IN", "ଟଙ୍କା"),
])
def test_offline_language_contract(offline_sdk, monkeypatch, lang, word):
    original = "Total ₹18,880 differs by ₹400."
    reordered = f"400 {word}, 18,880 {word}"
    offline_sdk.text.translate.return_value.translated_text = reordered
    offline_sdk.text_to_speech.convert.return_value.audios = ["stub"]
    monkeypatch.setattr(r_mod, "build_verdict_script",
                        lambda *a, lang, **kw: reordered if lang == "hi-IN" else original)
    result = r_mod.speak_verdict(Quote(), [], "ok", [], lang=lang)
    if lang == "hi-IN":
        offline_sdk.text.translate.assert_not_called()
    else:
        request = offline_sdk.text.translate.call_args.kwargs
        assert request["target_language_code"] == lang
        assert request["mode"] == "formal" and request["output_script"] == "fully-native"
    assert result.source == "live" and result.lang == lang and result.audio_base64 == "stub"
    audio = offline_sdk.text_to_speech.convert.call_args.kwargs
    assert audio["text"] == reordered and audio["language_code"] == lang
    assert audio["model"] == "bulbul:v4-flash"
    assert audio["speaker"] == r_mod.V4_SPEAKERS[lang]["default"]


@pytest.mark.parametrize(("source", "output"), [
    ("Please clarify.", "৯০০ টাকা"),
    ("Repairs 400", "৪০০ টাকা"),
    ("₹400", "₹400 and ₹400"),
    ("₹400 and ₹400", "৪০০ টাকা"),
    ("₹400", "−₹400"),
    ("₹400", "₹400.004"),
    ("₹400", "₹4,00"),
    ("₹400", "₹" + "9" * 100),
])
def test_rupee_drift_keeps_verified_source(offline_sdk, source, output):
    offline_sdk.text.translate.return_value.translated_text = output
    assert translate_text(source, "bn-IN") == (source, "abstain")


@pytest.mark.parametrize("bad_output", ["ভুল ₹4000", "Please check ₹৪০০", ""])
def test_rejected_translation_never_speaks_english_as_bengali(offline_sdk, monkeypatch, bad_output):
    original = "Check ₹400."
    monkeypatch.setattr(r_mod, "build_verdict_script", lambda *a, **kw: original)
    offline_sdk.text.translate.return_value.translated_text = bad_output
    result = r_mod.speak_verdict(Quote(), [], "ok", [], lang="bn-IN")
    assert (result.lang, result.source, result.script) == ("en-IN", "abstain", original)
    assert result.audio_base64 is None
    offline_sdk.text_to_speech.convert.assert_not_called()


def test_long_scripts_are_never_silently_cut(offline_sdk):
    text = "Check this charge. " * 110 + "₹400"
    assert translate_text(text, "bn-IN") == (text, "abstain")
    offline_sdk.text.translate.assert_not_called()
    assert r_mod._synthesize_tts(text, "en-IN", "garage", []) == (None, None)
    offline_sdk.text_to_speech.convert.assert_not_called()


def test_empty_audio_never_counts_as_live_success(offline_sdk):
    offline_sdk.text_to_speech.convert.return_value.audios = []
    events = []
    assert r_mod._synthesize_tts("Check ₹400", "en-IN", "garage", events) == (None, None)
    assert events[-1].source == "abstain"


