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
    from app.ratelimit import _http_budget_context

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    src_text = "On this ₹18880 estimate, we found a ₹400 arithmetic discrepancy."

    class GoodTranslate:
        def translate(self, **kwargs):
            return SimpleNamespace(translated_text="এই ₹18880 এস্টিমেটে ₹400 গণনার পার্থক্য পাওয়া গেছে।")

    monkeypatch.setattr(t_mod, "get_client", lambda: SimpleNamespace(text=GoodTranslate()))
    events: list = []
    with _http_budget_context():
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
    with _http_budget_context():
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
    from app.ratelimit import _http_budget_context

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 10)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 10_000)

    class ReorderedTranslate:
        def translate(self, **kwargs):
            return SimpleNamespace(translated_text="400 টাকার পার্থক্য 18,880 টাকার মোট থেকে।")

    monkeypatch.setattr(t_mod, "get_client", lambda: SimpleNamespace(text=ReorderedTranslate()))
    with _http_budget_context():
        out, src = translate_text("Total ₹18,880 differs by ₹400.", "bn-IN")
    assert src == "live"
    assert "400" in out and "18,880" in out


@pytest.fixture
def offline_sdk(monkeypatch):
    from app.ratelimit import _http_budget_context

    settings = get_settings()
    monkeypatch.setattr(settings, "bhaav_mode", "live")
    monkeypatch.setattr(settings, "sarvam_api_key", "mock-only")
    monkeypatch.setattr(settings, "translate_model", "mayura:v1")
    monkeypatch.setattr(settings, "max_daily_provider_calls", 50)
    monkeypatch.setattr(settings, "max_daily_spend_paise", 50_000)
    sdk = Mock()
    monkeypatch.setattr(t_mod, "get_client", lambda: sdk)
    monkeypatch.setattr(r_mod, "get_client", lambda: sdk)
    with _http_budget_context():
        yield sdk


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


@pytest.mark.parametrize(("lang", "output"), [
    ("mr-IN", "18880 रुपये. फरक ₹401 आहे."),
    ("kn-IN", "18880ರ ಅಂದಾಜು. ವ್ಯತ್ಯಾಸ 400 ರೂಪಾಯಿಗಳು."),
])
def test_spoken_verdict_rejects_drift_or_missing_unit(offline_sdk, monkeypatch, lang, output):
    original = "The estimate is ₹18880. The difference is ₹400."
    monkeypatch.setattr(r_mod, "build_verdict_script", lambda *a, **kw: original)
    offline_sdk.text.translate.return_value.translated_text = output
    result = r_mod.speak_verdict(Quote(), [], "ok", [], lang=lang)
    assert offline_sdk.text.translate.call_args.kwargs["input"] == (
        "The estimate is 18880 rupees. The difference is 400 rupees."
    )
    assert (result.script, result.source) == (original, "abstain")
    offline_sdk.text_to_speech.convert.assert_not_called()


def test_spoken_currency_preserves_paise_and_signed_amounts(offline_sdk):
    original = "Total ₹18,880.25. Credit ₹-400."
    output = "ಒಟ್ಟು 18880.25 ರೂಪಾಯಿ. ಕ್ರೆಡಿಟ್ -400 ರೂಪಾಯಿ."
    offline_sdk.text.translate.return_value.translated_text = output
    assert translate_text(original, "kn-IN", spoken_verdict=True) == (output, "live")
    assert offline_sdk.text.translate.call_args.kwargs["input"] == "Total 18,880.25 rupees. Credit -400 rupees."


@pytest.mark.parametrize("lang,unit", [("pa-IN", "ਰੁਪਏ"), ("ta-IN", "ரூபாய்")])
def test_reply_currency_expansion_and_split_paise(offline_sdk, lang, unit):
    original = "Total ₹16000.00, gap ₹400.00, credit -₹15.25."
    reply = f"16000 {unit}, 400 {unit}, -15.25 {unit}."
    offline_sdk.text.translate.return_value.translated_text = reply
    assert translate_text(original, lang) == (reply, "live")
    assert offline_sdk.text.translate.call_args.kwargs["input"] == (
        "Total 16000 rupees, gap 400 rupees, credit -15.25 rupees."
    )
    for bad in ("₹16000, ₹400. 00, -₹15.25", "₹16000, -₹15.25"):
        offline_sdk.text.translate.return_value.translated_text = bad
        assert translate_text(original, lang) == (original, "abstain")


def test_punjabi_dotted_unit_needs_exact_amounts(offline_sdk):
    source = "Estimate ₹18880. Difference ₹400."
    for unit, amount, expected in [("ਰੁ.", 400, "live"), ("ਰੁ.", 401, "abstain"), ("ਰੁਕੋ", 400, "abstain")]:
        offline_sdk.text.translate.return_value.translated_text = f"18880 ਰੁ. ਅਨੁਮਾਨਿਤ ਹਨ। ਫ਼ਰਕ {amount} {unit} ਹੈ।"
        assert translate_text(source, "pa-IN", spoken_verdict=True)[1] == expected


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


def test_dotted_indic_abbreviations_reject_unrelated_words_and_accept_oblique_forms(offline_sdk):
    from decimal import Decimal
    from app.numbers import extract_currency_amounts

    # Unrelated Devanagari word starting with 'रु' must not pass as a rupee unit
    assert extract_currency_amounts("400 रुकिए") == []
    assert extract_currency_amounts("400 रु. और 18,880 रुपये") == [Decimal("400"), Decimal("18880")]
    assert extract_currency_amounts("400 रुपीज आणि 18,880 रुपयांचा फरक") == [Decimal("400"), Decimal("18880")]
    assert extract_currency_amounts("400 రూపాయి 18,880 రూపాయలు") == [Decimal("400"), Decimal("18880")]
    assert extract_currency_amounts("400 ਰੁਪਿਆਂ 18,880 ਰੁਪਏ") == [Decimal("400"), Decimal("18880")]

    # Leading-minus rupee format (-₹400) expands cleanly for spoken verdicts
    offline_sdk.text.translate.return_value.translated_text = "क्रेडिट -400 रुपये."
    out, src = translate_text("Credit -₹400.", "mr-IN", spoken_verdict=True)
    assert src == "live"
    assert offline_sdk.text.translate.call_args.kwargs["input"] == "Credit -400 rupees."

    # Verdict copy formats Indian comma grouping and uses clear 'Request' wording (avoids literal 'Ask for' calques)
    from app.math_engine import build_verdict_text
    from app.schemas import LineItem, MathFinding
    q = Quote(
        vendor_type="garage",
        line_items=[LineItem(id="r1", description="Clutch", amount=Decimal("18480"))],
        total_stated=Decimal("18880"),
    )
    mf = [MathFinding(code="SUBTOTAL_MISMATCH", severity="red", expected=Decimal("18480"), actual=Decimal("18880"), delta=Decimal("400"), message="diff")]
    verdict = build_verdict_text(q, mf, "issues", [], lang="en-IN")
    assert "₹18,880" in verdict and "₹400" in verdict
    assert "stated estimate total" in verdict.lower()
    assert "request a corrected bill" in verdict.lower()


def test_recorded_garage_sample_audio_requires_exact_unmodified_match():
    client = TestClient(app)
    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()
    garage_quote = sample["quote"]

    # Unmodified synthetic garage sample serves pre-recorded live Bulbul v4 Flash MP3 across all 11 languages
    for entry in SUPPORTED_LANGUAGES:
        res = client.post("/api/verdict/speak", json={"quote": garage_quote, "lang": entry["code"]})
        assert res.status_code == 200
        body = res.json()
        assert body["source"] == "recorded_sample"
        assert body["audio_mime"] == "audio/mpeg"
        assert body["audio_base64"] and len(body["audio_base64"]) > 1000
        assert "400" in body["script"]

    # Editing ANY amount immediately invalidates recorded sample audio so stale ₹400 audio is never replayed
    edited = {**garage_quote, "line_items": [dict(r) for r in garage_quote["line_items"]]}
    edited["line_items"][2]["amount"] = "2800.00"
    res_edited = client.post("/api/verdict/speak", json={"quote": edited, "lang": "hi-IN"})
    assert res_edited.status_code == 200
    edited_body = res_edited.json()
    assert edited_body["source"] == "fixture"
    assert edited_body["audio_base64"] is None
    assert "400" not in edited_body["script"]


def test_garage_recordings_survive_checkout_newlines_only(monkeypatch):
    from pathlib import Path

    client = TestClient(app)
    quote = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()["quote"]
    extract = r_mod.get_settings().samples_dir / "synthetic_garage" / "extract.json"
    lf = extract.read_bytes().replace(b"\r\n", b"\n")
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: contents if path == extract else original(path))
    for contents in (lf, lf.replace(b"\n", b"\r\n")):
        for lang in SUPPORTED_LANGUAGES:
            response = client.post("/api/verdict/speak", json={"quote": quote, "lang": lang["code"]})
            assert response.json()["source"] == "recorded_sample"
    contents = lf + b" "
    response = client.post("/api/verdict/speak", json={"quote": quote, "lang": "hi-IN"})
    assert response.json()["audio_base64"] is None


def test_recorded_garage_sample_audio_invalidates_on_verdict_template_drift(monkeypatch):
    client = TestClient(app)
    sample = client.post("/api/analyze", data={"sample_id": "synthetic_garage"}).json()
    garage_quote = sample["quote"]

    # If build_verdict_script output ever drifts from pinned manifest SHA-256, fail closed to fresh fixture text
    monkeypatch.setattr(r_mod, "build_verdict_script", lambda *a, **kw: "Drifted verdict copy ₹18,880")
    res = client.post("/api/verdict/speak", json={"quote": garage_quote, "lang": "en-IN"})
    assert res.status_code == 200
    body = res.json()
    assert body["source"] == "fixture"
    assert body["audio_base64"] is None
    assert body["script"] == "Drifted verdict copy ₹18,880"


@pytest.mark.parametrize("bad_split", ["400. 00 ரூபாய்", "400 .00 ரூபாய்", "400 . 00 ரூபாய்"])
def test_split_decimal_variants_rejected_in_translation(offline_sdk, bad_split):
    offline_sdk.text.translate.return_value.translated_text = f"வித்தியாசம் {bad_split}."
    out, src = translate_text("Difference ₹400.00.", "ta-IN")
    assert src == "abstain"
    assert out == "Difference ₹400.00."


def test_punjabi_and_tamil_draft_expansion_preserves_negatives_and_non_zero_paise(offline_sdk):
    offline_sdk.text.translate.return_value.translated_text = "ਕ੍ਰੈਡਿਟ -400 ਰੁ. ਅਤੇ ਬਕਾਇਆ 15,600.50 ਰੁ."
    out, src = translate_text("Credit -₹400.00 and balance ₹15,600.50.", "pa-IN")
    assert src == "live"
    assert offline_sdk.text.translate.call_args.kwargs["input"] == "Credit -400 rupees and balance 15,600.50 rupees."
    assert "-400" in out and "15,600.50" in out




