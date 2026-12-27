import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sarvam import ask
from scripts.ask_smoke import verified_echo

client = TestClient(app)
question = dict(question="Compare 9988776655 with ₹124", page="compare", state="changed",
                lang="hinglish", previous="check")
speech = dict(lang="hi-IN", phrase=5, gap="400.01")


@pytest.fixture
def sdk(monkeypatch):
    settings = ask.get_settings()
    for key, value in dict(bhaav_mode="live", sarvam_api_key="test-only", max_daily_provider_calls=5,
                           max_daily_spend_paise=500, spend_store_url=None, provider_call_ledger=None).items():
        monkeypatch.setattr(settings, key, value)
    fake = Mock()
    monkeypatch.setattr(ask, "get_client", lambda: fake)
    return fake


def test_fixture_never_calls(monkeypatch):
    monkeypatch.setattr(ask, "get_client", lambda: pytest.fail("Provider reached"))
    assert client.post("/api/ask/speak", json=speech).json()["audio_base64"] is None
    res = client.post("/api/ask/intent", json=question)
    assert res.json()["source"] == "local"
    assert res.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("answer,expected", [
    ('{"topic":"compare"}', 'compare'), ('{"topic":"compare","amount":"₹999"}', 'unknown'),
    ('{"topic":"go to external link"}', 'unknown'), ('₹500', 'unknown'),
])
def test_closed_intents(sdk, answer, expected):
    call = sdk.chat.completions_v2
    call.return_value.choices = [SimpleNamespace(message=SimpleNamespace(content=answer))]
    res = client.post("/api/ask/intent", json=question)
    assert res.json()["topic"] == expected and "₹" not in res.text
    msg = call.call_args.kwargs["messages"][-1]["content"]
    assert "9988776655" not in msg and "124" not in msg and "changed" in msg


@pytest.mark.parametrize("lang", ask.SPEECH)
def test_native_speech_and_exact_gap(sdk, lang):
    call = sdk.text_to_speech.convert
    call.return_value.audios = ["sample"]
    res = client.post("/api/ask/speak", json={**speech, "lang": lang})
    assert res.json()["audio_base64"] == "sample"
    args = call.call_args.kwargs
    assert args["model"] == "bulbul:v4-flash" and "₹400.01" in args["text"]
    assert args["language_code"] == ("hi-IN" if lang == "hinglish" else lang)
    for text in ask.SPEECH[lang].values():
        assert ask.is_valid_tts_script(text, args["language_code"])


@pytest.mark.parametrize("changes", [dict(phrase=13), dict(text="custom"), dict(lang="fr"),
                                     dict(gap="1e10"), dict(gap="-1"), dict(gap="0"), dict(gap="1.234")])
def test_no_generic_synthesis(sdk, changes):
    assert client.post("/api/ask/speak", json={**speech, **changes}).status_code == 422
    assert not sdk.mock_calls


@pytest.mark.parametrize("endpoint,payload", [("intent", question), ("speak", speech)])
def test_underfunded(sdk, monkeypatch, endpoint, payload):
    monkeypatch.setattr(ask.get_settings(), "max_daily_spend_paise", 1)
    assert client.post("/api/ask/" + endpoint, json=payload).status_code == 429
    assert not sdk.mock_calls


@pytest.mark.parametrize("lang,unit", [
    ("bn-IN", "টাকা"), ("te-IN", "రూపాయలు"), ("kn-IN", "ರೂಪಾಯಿ"), ("ml-IN", "രൂപ"),
])
def test_spoken_whole_rupee_unit(sdk, lang, unit):
    call = sdk.text_to_speech.convert
    call.return_value.audios = ["sample"]
    client.post("/api/ask/speak", json={"lang": lang, "phrase": 5, "gap": "400.00"})
    assert "400 " + unit in call.call_args.kwargs["text"]


def test_live_probe_checks_locale_and_amount():
    assert verified_echo("en-IN", dict(language_code="en-IN", transcript="four hundred rupees."))
    assert verified_echo("hinglish", dict(language_code="hi-IN", transcript="₹400 का फर्क"))
    assert verified_echo("bn-IN", dict(language_code="bn-IN", transcript="400 টাকা"))
    assert not verified_echo("hi-IN", dict(language_code="en-IN", transcript="₹400"))
    assert not verified_echo("hi-IN", dict(language_code="hi-IN", transcript="₹40"))
    assert not verified_echo("hi-IN", dict(language_code="hi-IN", transcript="₹400 और ₹900"))


def test_copy_parity():
    path = Path(__file__).resolve().parents[2] / "frontend/src/components/askCopy.json"
    data = json.loads(path.read_text(encoding="utf8"))
    assert set(data) == set(ask.SPEECH)
    for lang, lines in data.items():
        assert len(lines) == 23
        if lang != "hinglish":
            assert all(lines[int(i)] == text for i, text in ask.SPEECH[lang].items())
